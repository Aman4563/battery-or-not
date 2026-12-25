"""Prints the published texts of the RECON-SL archive and the column names of its tables.

No data row is printed: only the first line of each table, and names that look like numbers are masked.
"""

import csv
import io
import re
import subprocess
import sys
import tempfile
import zipfile

TEXTS = re.compile(r"readme|licen|terms|dictionary|consent", re.I)


def main(path: str) -> None:
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        for member in members:
            print("MEMBER", member.filename, member.file_size)
        for member in members:
            name = member.filename.rsplit("/", 1)[-1]
            if TEXTS.search(name) and not name.startswith("."):
                print(f"\n===== TEXT {member.filename} =====")
                print(archive.read(member)[:60000].decode("utf-8", "replace"))
            elif name.lower().endswith(".csv") and not name.startswith("."):
                with archive.open(member) as raw:
                    line = raw.readline(20000).decode("utf-8-sig", "replace")
                fields = next(csv.reader(io.StringIO(line)), [])
                shown = [re.sub(r"\d", "#", f) if re.search(r"\d{3}", f) else f for f in fields]
                print("HEADER", member.filename, len(fields), shown if len(fields) <= 80 else "(too many)")
        for member in members:
            if member.filename.lower().endswith(".pdf") and "questionnaire" in member.filename.lower():
                with tempfile.NamedTemporaryFile(suffix=".pdf") as out:
                    out.write(archive.read(member))
                    out.flush()
                    try:
                        text = subprocess.run(
                            ["pdftotext", "-layout", out.name, "-"], capture_output=True, text=True, check=True
                        ).stdout
                    except (OSError, subprocess.CalledProcessError):
                        print("PDF not read:", member.filename)
                        continue
                lines = text.splitlines()
                wanted = re.compile(r"consent|commercial|confidential|research purpose|licen|permission", re.I)
                print(f"\n===== LINES of {member.filename} ({len(lines)} lines) =====")
                for i, one in enumerate(lines):
                    if wanted.search(one):
                        print(i, " ".join(lines[max(0, i - 1) : i + 2]).split() and " ".join(" ".join(lines[max(0, i - 1) : i + 2]).split()))


if __name__ == "__main__":
    main(sys.argv[1])
