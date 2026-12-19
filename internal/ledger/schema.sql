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
    pending boolean NOT NULL CHECK (NOT pending OR (account_id = 1 AND delta > 0)),
    PRIMARY KEY (request_id, account_id)
);
CREATE INDEX pending_credits ON entries (account_id) WHERE pending;

CREATE TABLE outbox (
    request_id bigint PRIMARY KEY REFERENCES transfers,
    payer integer NOT NULL,
    payee integer NOT NULL,
    amount bigint NOT NULL
);

CREATE VIEW balances AS
    SELECT a.id, a.balance + coalesce(c.total, 0) AS balance
    FROM accounts a LEFT JOIN (
        SELECT account_id, sum(delta) AS total FROM entries WHERE pending GROUP BY account_id
    ) c ON c.account_id = a.id;

-- Serialize with other folds and debits. Concurrent credits outside the
-- UPDATE snapshot remain pending, independent of request or commit order.
CREATE FUNCTION fold_credits() RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE total bigint;
BEGIN
    PERFORM id FROM accounts WHERE id = 1 FOR NO KEY UPDATE;
    WITH folded AS (
        UPDATE entries SET pending = false WHERE pending RETURNING delta
    ) SELECT coalesce(sum(delta), 0) INTO total FROM folded;
    IF total <> 0 THEN
        UPDATE accounts SET balance = balance + total WHERE id = 1;
    END IF;
    RETURN total;
END;
$$;

CREATE FUNCTION post(k bigint, src integer, dst integer, value bigint, append_hot boolean)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE deferred_credit boolean := append_hot AND dst = 1;
BEGIN
    PERFORM id FROM accounts WHERE id IN (src, dst) AND NOT (deferred_credit AND id = 1)
        ORDER BY id FOR NO KEY UPDATE;

    INSERT INTO transfers VALUES (k, src, dst, value) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        IF NOT EXISTS (SELECT FROM transfers WHERE request_id = k
                       AND (payer, payee, amount) = (src, dst, value)) THEN
            RAISE EXCEPTION 'conflicting request %', k;
        END IF;
        RETURN;
    END IF;

    IF append_hot AND src = 1 THEN
        PERFORM fold_credits();
    END IF;
    UPDATE accounts SET balance = balance - value WHERE id = src;
    IF NOT deferred_credit THEN
        UPDATE accounts SET balance = balance + value WHERE id = dst;
    END IF;
    INSERT INTO entries VALUES (k, src, -value, false), (k, dst, value, deferred_credit);
    INSERT INTO outbox VALUES (k, src, dst, value);
END;
$$;

-- Pre-lock the union in global order before posting any member.
CREATE FUNCTION post_batch(keys bigint[], sources integer[], destinations integer[], amounts bigint[])
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM accounts WHERE id = ANY(sources || destinations)
        ORDER BY id FOR NO KEY UPDATE;
    FOR i IN 1..cardinality(keys) LOOP
        PERFORM post(keys[i], sources[i], destinations[i], amounts[i], false);
    END LOOP;
END;
$$;

-- The caller has already admitted the transfers. A shared commit is allowed
-- only once each member's business result is known. A database error other
-- than a business rejection rolls back the whole group.
CREATE FUNCTION post_group(keys bigint[], sources integer[], destinations integer[], amounts bigint[])
RETURNS text[] LANGUAGE plpgsql AS $$
DECLARE
    codes text[] := array_fill(''::text, ARRAY[cardinality(keys)]);
BEGIN
    PERFORM id FROM accounts WHERE id = ANY(sources || destinations)
        ORDER BY id FOR NO KEY UPDATE;
    FOR i IN 1..cardinality(keys) LOOP
        BEGIN
            PERFORM post(keys[i], sources[i], destinations[i], amounts[i], false);
        EXCEPTION
            WHEN check_violation OR foreign_key_violation OR numeric_value_out_of_range OR raise_exception THEN
                codes[i] := SQLSTATE;
        END;
    END LOOP;
    RETURN codes;
END;
$$;
