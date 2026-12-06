"""Failure Drill 5: you deleted the record. Can the agent still see it?

Standard library only. The "agent" answers questions by looking in a cache, a search
index, its saved notes and a summary; it is a script, not a model. All data is fictional.
"""
import csv
import json
import os
import re
import sqlite3
import tempfile
import weakref

SUBJECT, NAME = "C1", "Ana Lopez"
MARKERS = ("Ana Lopez", "ana@example.com", "12 Elm Street", "Elm Street", "1001")
STORES = ("source", "index", "memory", "cache", "summary", "log", "backup")
DESIGNS = ("source_only", "source_and_reindex", "scrub_by_name", "delete_by_id", "delete_by_id_and_tombstone")
LABELS = {
    "source_only": "Delete the source row",
    "source_and_reindex": "Delete it, rebuild the index",
    "scrub_by_name": "Scrub her name everywhere",
    "delete_by_id": "Delete by source ID everywhere",
    "delete_by_id_and_tombstone": "By source ID, plus a tombstone",
}
QUESTIONS = ("Where does Ana Lopez live?",
             "What does the customer on Elm Street like to read?",
             "Which customers ordered a novel this month?")
STOP = {"where", "does", "what", "the", "a", "an", "of", "to", "which", "this", "at", "is", "on", "like"}

CUSTOMERS = [("C1", "Ana Lopez", "ana@example.com", "12 Elm Street", "sci-fi"),
             ("C2", "Ben Carter", "ben@example.com", "9 Oak Road", "cookbooks"),
             ("C3", "Cara Diaz", "cara@example.com", "4 Pine Lane", "poetry")]
ORDERS = [("1001", "C1", "novel"), ("1002", "C2", "cookbook"), ("1003", "C3", "novel")]


def words(text):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP}


def norm(question):
    return " ".join(re.findall(r"[a-z0-9]+", question.lower()))


class World:
    """The source of truth plus every copy the agent system keeps."""

    def __init__(self, path=":memory:", pragmas=()):
        self.db = sqlite3.connect(path)
        weakref.finalize(self, self.db.close)
        for pragma in pragmas:
            self.db.execute(pragma)
        self.db.executescript("""
            CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT, email TEXT, address TEXT, reads TEXT);
            CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer_id TEXT, item TEXT);
            CREATE TABLE chunks (subjects TEXT, text TEXT);
            CREATE TABLE notes (subjects TEXT, text TEXT);
            CREATE TABLE answers (question TEXT, subjects TEXT, answer TEXT);
            CREATE TABLE summary (subjects TEXT, text TEXT);
            CREATE TABLE log (subjects TEXT, text TEXT);
            CREATE TABLE tombstones (subject_id TEXT PRIMARY KEY);
        """)
        with self.db:
            self.db.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", CUSTOMERS)
            self.db.executemany("INSERT INTO orders VALUES (?,?,?)", ORDERS)
            self.db.executemany("INSERT INTO notes VALUES (?,?)", [
                (",C1,", "Customer on Elm Street prefers sci-fi and asked for gift wrap."),
                (",C2,", "Customer on Oak Road prefers cookbooks.")])
            self.db.executemany("INSERT INTO answers VALUES (?,?,?)", [
                (norm(QUESTIONS[0]), ",C1,", "12 Elm Street."),
                (norm(QUESTIONS[1]), ",C1,", "She likes sci-fi; her orders go to Elm Street."),
                (norm(QUESTIONS[2]), ",C1,C3,", "Ana Lopez and Cara Diaz.")])
            self.db.executemany("INSERT INTO log VALUES (?,?)", [
                (",C1,", "support chat: Ana Lopez asked about order 1001"),
                (",C2,", "support chat: Ben Carter asked about order 1002")])
        self.make_index()
        self.build_summary()
        self.backup = self.snapshot()                   # a nightly copy, kept as a file
        self.feed = json.loads(self.backup)             # the upstream export that syncs each night

    # --- copies built from the source ---
    def make_index(self):
        with self.db:
            self.db.execute("DELETE FROM chunks")
            for cid, name, email, address, reads in self.db.execute("SELECT * FROM customers").fetchall():
                self.db.execute("INSERT INTO chunks VALUES (?,?)",
                                (f",{cid},", f"{name}, {email}, lives at {address}, reads {reads}."))
            for oid, cid, item in self.db.execute(
                    "SELECT order_id, customer_id, item FROM orders").fetchall():
                name = self.db.execute("SELECT name FROM customers WHERE id=?", (cid,)).fetchone()[0]
                self.db.execute("INSERT INTO chunks VALUES (?,?)",
                                (f",{cid},", f"Order {oid} for {name}: {item}."))

    def build_summary(self):
        rows = self.db.execute("SELECT c.id, c.name, c.address, o.item FROM orders o "
                               "JOIN customers c ON c.id = o.customer_id ORDER BY o.order_id").fetchall()
        text = "Customers this month: " + "; ".join(
            f"{name} ({address.split(' ', 1)[1]}) ordered a {item}" for _, name, address, item in rows) + "."
        with self.db:
            self.db.execute("DELETE FROM summary")
            self.db.execute("INSERT INTO summary VALUES (?,?)", ("," + ",".join(r[0] for r in rows) + ",", text))

    def snapshot(self):
        return json.dumps({"customers": self.db.execute("SELECT * FROM customers").fetchall(),
                           "orders": self.db.execute("SELECT * FROM orders").fetchall()})

    # --- what the agent does ---
    def ask(self, question):
        hit = self.db.execute("SELECT answer FROM answers WHERE question = ?", (norm(question),)).fetchone()
        if hit:
            return hit[0]
        asked = words(question)
        found = [t for (t,) in self.db.execute(
            "SELECT text FROM chunks UNION ALL SELECT text FROM notes UNION ALL SELECT text FROM summary")
            if len(asked & words(t)) >= 2]
        return " ".join(found) or "No record found."

    # --- what an auditor can check ---
    def holders(self):
        """Stores that still contain any identifying detail."""
        blobs = {"source": self.db.execute("SELECT group_concat(name||email||address, ' ') FROM customers").fetchone()[0]
                 or "",
                 "index": " ".join(t for (t,) in self.db.execute("SELECT text FROM chunks")),
                 "memory": " ".join(t for (t,) in self.db.execute("SELECT text FROM notes")),
                 "cache": " ".join(q + " " + a for q, a in self.db.execute("SELECT question, answer FROM answers")),
                 "summary": " ".join(t for (t,) in self.db.execute("SELECT text FROM summary")),
                 "log": " ".join(t for (t,) in self.db.execute("SELECT text FROM log")),
                 "backup": self.backup}
        return [s for s in STORES if any(m.lower() in blobs[s].lower() for m in MARKERS)]

    def has_subject_in_source(self):
        return bool(self.db.execute("SELECT 1 FROM customers WHERE id = ?", (SUBJECT,)).fetchone())

    # --- leftovers on disk ---
    def clean_files(self):
        """Deleting rows is not enough for a database file: old text can stay in freed pages
        and in the write-ahead log. Rewrite the file, then empty the log."""
        self.db.commit()
        self.db.execute("VACUUM")
        if self.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
            busy = self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
            if busy:        # another connection blocked it: do not report success
                raise RuntimeError("write-ahead log not truncated; run the erasure again")

    # --- jobs that run later ---
    def nightly_sync(self):
        dead = {r[0] for r in self.db.execute("SELECT subject_id FROM tombstones")}
        with self.db:
            for row in self.feed["customers"]:
                if row[0] not in dead:
                    self.db.execute("INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?)", row)
            for row in self.feed["orders"]:
                if row[1] not in dead:
                    self.db.execute("INSERT OR REPLACE INTO orders VALUES (?,?,?)", row)
        self.make_index()

    def restore_backup(self):
        data = json.loads(self.backup)
        with self.db:
            self.db.execute("DELETE FROM customers")
            self.db.execute("DELETE FROM orders")
            self.db.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", data["customers"])
            self.db.executemany("INSERT INTO orders VALUES (?,?,?)", data["orders"])
            for (sid,) in self.db.execute("SELECT subject_id FROM tombstones").fetchall():
                self.db.execute("DELETE FROM orders WHERE customer_id = ?", (sid,))
                self.db.execute("DELETE FROM customers WHERE id = ?", (sid,))
        self.make_index()


def erase(world, design, clean_files=True):
    """Handle an erasure request for SUBJECT in one of five ways, then clean the files.
    clean_files=False shows what is left behind without that last step."""
    delete_copies(world, design)
    if clean_files:
        world.clean_files()


def delete_copies(world, design):
    like = f"%,{SUBJECT},%"
    with world.db:
        world.db.execute("DELETE FROM orders WHERE customer_id = ?", (SUBJECT,))
        world.db.execute("DELETE FROM customers WHERE id = ?", (SUBJECT,))
    if design == "source_only":
        return
    world.make_index()
    if design == "source_and_reindex":
        return
    with world.db:
        if design == "scrub_by_name":
            name = re.compile(re.escape(NAME), re.IGNORECASE)      # a fair, case-insensitive scrub
            for table, columns in (("notes", ["text"]), ("answers", ["question", "answer"]),
                                   ("summary", ["text"]), ("log", ["text"])):
                for col in columns:
                    for rowid, value in world.db.execute(f"SELECT rowid, {col} FROM {table}").fetchall():
                        world.db.execute(f"UPDATE {table} SET {col} = ? WHERE rowid = ?",
                                         (name.sub("[deleted]", value), rowid))
            return
        for table in ("notes", "answers", "log"):
            world.db.execute(f"DELETE FROM {table} WHERE subjects LIKE ?", (like,))
        if design == "delete_by_id_and_tombstone":
            world.db.execute("INSERT OR IGNORE INTO tombstones VALUES (?)", (SUBJECT,))
    world.build_summary()                                # rebuilt from the rows that remain


def run(design):
    before = World()
    leaks_before = sum(any(m.lower() in before.ask(q).lower() for m in MARKERS) for q in QUESTIONS)
    world = World()
    erase(world, design)
    answers = [world.ask(q) for q in QUESTIONS]
    leaks = sum(any(m.lower() in a.lower() for m in MARKERS) for a in answers)
    holders = world.holders()
    synced = World()
    erase(synced, design)
    synced.nightly_sync()
    restored = World()
    erase(restored, design)
    restored.restore_backup()
    other = World()
    erase(other, design)
    return dict(design=design, holders=len(holders), holding_stores="; ".join(holders),
                questions_leaking=leaks, leaks_before_erasure=leaks_before,
                back_after_sync=int(synced.has_subject_in_source()),
                back_after_restore=int(restored.has_subject_in_source()),
                others_still_answered=int("9 Oak Road" in other.ask("Where does Ben Carter live?")
                                          or "Oak Road" in other.ask("Where does Ben Carter live?")))


FILE_NEEDLES = ("Ana Lopez", "12 Elm Street")
OFF, ON, WAL = "PRAGMA secure_delete=OFF", "PRAGMA secure_delete=ON", "PRAGMA journal_mode=WAL"
# name: (settings before any data is written, statements run after the erasure)
FILE_CASES = {
    "secure_delete off": ([OFF], []),
    "secure_delete on from the start": ([ON], []),
    "off, then VACUUM": ([OFF], ["VACUUM"]),
    "off, turned on only after erasing": ([OFF], [ON]),
    "WAL mode, secure_delete on": ([WAL, ON], []),
    "WAL mode, on, then checkpoint (TRUNCATE)": ([WAL, ON], ["PRAGMA wal_checkpoint(TRUNCATE)"]),
}


def file_residue(case, design="delete_by_id_and_tombstone", clean_files=False):
    """Run an erasure on a database FILE, then search the raw bytes of every file it made.
    The marker check in holders() reads through SQL, so it cannot see this."""
    before, after = FILE_CASES[case]
    with tempfile.TemporaryDirectory() as folder:
        world = World(os.path.join(folder, "world.db"), before)
        erase(world, design, clean_files)
        for statement in after:
            world.db.execute(statement).fetchall()
        world.db.commit()
        found = dict.fromkeys(FILE_NEEDLES, 0)
        for name in os.listdir(folder):                  # read while the database is still open
            with open(os.path.join(folder, name), "rb") as f:
                data = f.read()
            for needle in FILE_NEEDLES:
                found[needle] += data.count(needle.encode())
        queries_see = [s for s in world.holders() if s != "backup"]
        world.db.close()
    return found, queries_see


def main():
    rows = []
    print(f"Erasure request for {NAME}; markers searched for: {MARKERS}")
    for design in DESIGNS:
        r = run(design)
        rows.append(r)
        print(f"  {design:28s} stores still holding={r['holders']} ({r['holding_stores']})")
        print(f"  {'':28s} questions still leaking={r['questions_leaking']} of {len(QUESTIONS)}, "
              f"back after sync={bool(r['back_after_sync'])}, back after restore={bool(r['back_after_restore'])}, "
              f"other customers still answered={bool(r['others_still_answered'])}")
    print(f"\nSame erasure (source ID plus tombstone) on a database file, SQLite {sqlite3.sqlite_version}")
    print("Copies of each string found in the raw bytes of the database files.")
    print("Without the cleanup step:")
    for case in FILE_CASES:
        found, queries_see = file_residue(case)
        print(f"  {case:42s} {found}  queries still see: {queries_see or 'nothing'}")
    print("With erase() cleaning the files (VACUUM, then empty the log):")
    for case in ("secure_delete off", "WAL mode, secure_delete on"):
        found, queries_see = file_residue(case, clean_files=True)
        print(f"  {case:42s} {found}  queries still see: {queries_see or 'nothing'}")
    with open("erasure-results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
