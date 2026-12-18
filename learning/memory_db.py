import sqlite3
from pathlib import Path

DB_PATH = "data/memory/user_learning.db"


class MemoryDB:

    def __init__(self):

        Path("data/memory").mkdir(parents=True, exist_ok=True)

        self.conn = sqlite3.connect(DB_PATH)
        self.create_table()

    def create_table(self):

        query = """
        CREATE TABLE IF NOT EXISTS learning_memory (

            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity TEXT,
            entity_type TEXT,
            decision TEXT,
            confidence REAL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """

        self.conn.execute(query)
        self.conn.commit()

    def store(self, entity, entity_type, decision, confidence):

        query = """
        INSERT INTO learning_memory
        (entity, entity_type, decision, confidence)
        VALUES (?, ?, ?, ?)
        """

        self.conn.execute(query, (entity, entity_type, decision, confidence))
        self.conn.commit()

    def get_decision(self, entity):

        query = """
        SELECT decision
        FROM learning_memory
        WHERE entity = ?
        ORDER BY id DESC
        LIMIT 1
        """

        cursor = self.conn.execute(query, (entity,))
        result = cursor.fetchone()

        if result:
            return result[0]

        return None