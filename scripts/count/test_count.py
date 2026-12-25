"""Made-up homes only."""

import io
import sys
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).parent))
import count  # noqa: E402

YEAR = count.LONDON_MONTHS


class Rules(unittest.TestCase):
    def test_gap_of_24_hours_is_allowed_and_25_is_not(self):
        good = bytearray([1]) * 8760
        good[100:124] = bytes(24)
        self.assertEqual(count.month_ok(good, YEAR, set())[0], True)
        good[124] = 0
        self.assertEqual(count.month_ok(good, YEAR, set())[0], False)

    def test_month_needs_nine_hours_in_ten(self):
        good = bytearray([1]) * 8760
        good[0:750:10] = bytes(75)  # 75 of 744 is over 10%
        self.assertEqual(count.month_ok(good, YEAR, set())[:2], [False, True])

    def test_running_total_counts_end_to_end(self):
        with TemporaryDirectory() as folder:
            path = Path(folder, "a.zip")
            head = "household_ID,timestamp,date,time,obis,importkwh(kwh)\n"
            stamp = datetime(2023, 10, 1)
            lines = []
            while stamp < datetime(2024, 10, 1, 0, 15):
                lines.append(f"made-up,x,{stamp:%Y-%m-%d},{stamp:%H:%M:%S},r,1\n")
                stamp += timedelta(minutes=15)
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("a/15min_interval/smart_15min_1.csv", head + "".join(lines))
            out = io.StringIO()
            with redirect_stdout(out):
                count.sri_lanka(path)
            self.assertIn("12 usable months from 2023-10: 1", out.getvalue())
            self.assertIn("12 usable months from 2023-11: 0", out.getvalue())
            self.assertNotIn("made-up", out.getvalue())


if __name__ == "__main__":
    unittest.main()
