"""Test the reported problem: run erasure.py's World on a database FILE,
erase Ana, then compare what queries see with what is still in the file.
Add --old to skip the cleanup step and see the problem as it was reported.

    python3 reproduce_residue.py off --old  # the reported problem
    python3 reproduce_residue.py            # the same case with the fixed erase()
    python3 reproduce_residue.py on         # secure_delete on before any data is written
    python3 reproduce_residue.py vacuum     # off, then VACUUM after erasing
    python3 reproduce_residue.py late       # off, switched on only after erasing
    python3 reproduce_residue.py wal        # WAL mode with secure_delete on
    python3 reproduce_residue.py wal-fixed  # the same, then a truncating checkpoint

The database is left in ./residue-test/ so you can inspect it yourself.
"""
import shutil
import sqlite3
import sys
from pathlib import Path

import erasure

OFF, ON, WAL = "PRAGMA secure_delete=OFF", "PRAGMA secure_delete=ON", "PRAGMA journal_mode=WAL"
CASES = {"off": ([OFF], []), "on": ([ON], []), "vacuum": ([OFF], ["VACUUM"]), "late": ([OFF], [ON]),
         "wal": ([WAL, ON], []), "wal-fixed": ([WAL, ON], ["PRAGMA wal_checkpoint(TRUNCATE)"])}


def main(case="off", clean_files=True):
    before, after = CASES[case]
    folder = Path("residue-test") / case
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)

    world = erasure.World(str(folder / "world.db"), before)
    erasure.erase(world, "delete_by_id_and_tombstone", clean_files)
    for statement in after:
        world.db.execute(statement).fetchall()
    world.db.commit()

    print(f"case: {case}   cleanup: {'on (fixed erase)' if clean_files else 'off (--old)'}"
          f"   SQLite {sqlite3.sqlite_version}")
    print("what queries see (the article's marker check):", world.holders())
    print("what is in the raw files:")
    for path in sorted(folder.iterdir()):               # read while the database is still open
        data = path.read_bytes()
        print(f"  {path}: 'Ana Lopez' x{data.count(b'Ana Lopez')}, "
              f"'12 Elm Street' x{data.count(b'12 Elm Street')}")
    if case.startswith("wal"):
        print("note: closing the database normally removes the -wal file, so inspect it now")
        if sys.stdin.isatty():
            input("press Enter to close... ")
    world.db.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--old"]
    main(*args[:1], clean_files="--old" not in sys.argv)
