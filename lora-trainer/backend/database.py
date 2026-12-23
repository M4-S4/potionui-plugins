TOUCH = "updated_at = CURRENT_TIMESTAMP"


def cursor():
    from src.plugin_api import db

    return db.get_cursor()


def rows(query, parameters=()):
    with cursor() as opened:
        opened.execute(query, parameters)
        return [dict(row) for row in opened.fetchall()]


def fetch(opened, table, row_id):
    opened.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,))
    row = opened.fetchone()
    return None if row is None else dict(row)


def find(table, row_id):
    with cursor() as opened:
        return fetch(opened, table, row_id)


def insert(opened, table, values):
    opened.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})", tuple(values.values()))
    return fetch(opened, table, values["id"])


def update(opened, table, row_id, changes, *touched):
    assignments = ", ".join([*(f"{column} = ?" for column in changes), *touched])
    opened.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*changes.values(), row_id))
    return fetch(opened, table, row_id)
