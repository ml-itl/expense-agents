-- The tables of expense-tracker-bot, as SQLAlchemy creates them there.
CREATE TABLE categories (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	share_factor NUMERIC(5, 4) NOT NULL,
	emoji VARCHAR(16) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT factor_in_range CHECK (share_factor BETWEEN 0 AND 1),
	UNIQUE (name)
);

CREATE TABLE settlements (
	id INTEGER NOT NULL,
	occurred_on DATE NOT NULL,
	amount NUMERIC(10, 2) NOT NULL,
	person VARCHAR(9) NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT settlement_amount_positive CHECK (amount > 0),
	CONSTRAINT known_settlement_person CHECK (person IN ('reference', 'other'))
);

CREATE TABLE subcategories (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	category_id INTEGER NOT NULL,
	emoji VARCHAR(16) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (name),
	FOREIGN KEY(category_id) REFERENCES categories (id)
);

CREATE TABLE expenses (
	id INTEGER NOT NULL,
	description VARCHAR(200) NOT NULL,
	subcategory_id INTEGER NOT NULL,
	share_factor NUMERIC(5, 4) NOT NULL,
	share_reference NUMERIC(10, 2) NOT NULL GENERATED ALWAYS AS ((CAST(ROUND(amount * 100) AS INTEGER) * CAST(ROUND(share_factor * 10000) AS INTEGER) + 5000) / 10000 / 100.0) VIRTUAL,
	share_other NUMERIC(10, 2) NOT NULL GENERATED ALWAYS AS (ROUND(amount - share_reference, 2)) VIRTUAL,
	occurred_on DATE NOT NULL,
	amount NUMERIC(10, 2) NOT NULL,
	person VARCHAR(9) NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT expense_amount_positive CHECK (amount > 0),
	CONSTRAINT expense_factor_in_range CHECK (share_factor BETWEEN 0 AND 1),
	CONSTRAINT known_expense_person CHECK (person IN ('reference', 'other')),
	FOREIGN KEY(subcategory_id) REFERENCES subcategories (id)
);
