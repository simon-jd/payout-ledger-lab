-- One database per run. Amounts are integer minor units.
CREATE TABLE accounts (
    id integer PRIMARY KEY,
    balance bigint NOT NULL CHECK (balance >= 0)
) WITH (fillfactor = 80);

CREATE TABLE transfers (
    request_id bigint PRIMARY KEY,
    payer integer NOT NULL REFERENCES accounts,
    payee integer NOT NULL REFERENCES accounts,
    amount bigint NOT NULL CHECK (amount > 0),
    CHECK (payer <> payee)
);

CREATE TABLE entries (
    request_id bigint NOT NULL REFERENCES transfers,
    account_id integer NOT NULL REFERENCES accounts,
    delta bigint NOT NULL CHECK (delta <> 0),
    PRIMARY KEY (request_id, account_id)
);

CREATE TABLE outbox (
    request_id bigint PRIMARY KEY REFERENCES transfers,
    payer integer NOT NULL,
    payee integer NOT NULL,
    amount bigint NOT NULL
);

-- Called as a single statement in an implicit READ COMMITTED transaction.
CREATE FUNCTION post(k bigint, src integer, dst integer, value bigint)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM accounts WHERE id IN (src, dst) ORDER BY id FOR NO KEY UPDATE;

    INSERT INTO transfers VALUES (k, src, dst, value) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        IF NOT EXISTS (SELECT FROM transfers WHERE request_id = k
                       AND (payer, payee, amount) = (src, dst, value)) THEN
            RAISE EXCEPTION 'conflicting request %', k;
        END IF;
        RETURN;
    END IF;

    UPDATE accounts SET balance = balance - value WHERE id = src;
    UPDATE accounts SET balance = balance + value WHERE id = dst;
    INSERT INTO entries VALUES (k, src, -value), (k, dst, value);
    INSERT INTO outbox VALUES (k, src, dst, value);
END;
$$;
