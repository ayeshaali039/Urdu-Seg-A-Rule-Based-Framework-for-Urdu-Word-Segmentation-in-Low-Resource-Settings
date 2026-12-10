"""Write the adjudication sheet (and the excluded-sentence list) as an Excel workbook that shows
Urdu correctly: right-to-left sheets, an Arabic-script font, wrapped text.

Usage: python make_adjudication_xlsx.py data/v2 data/v2/adjudication.xlsx
Fill column E ("tokens") on the "Adjudication" sheet and save; build_gold_v2.py reads the
filled workbook directly (data/v2/adjudicated.xlsx) or a CSV with the same columns.
"""
import csv, sys
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

FONT = "Arial"          # ships with Windows/macOS and covers Urdu; swap for "Jameel Noori Nastaleeq" if installed
HEAD = PatternFill("solid", fgColor="DDE7F3")
FILL_ME = PatternFill("solid", fgColor="FFF4C2")


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def sheet(ws, header, data, widths, highlight=None):
    ws.sheet_view.rightToLeft = True
    ws.append(header)
    for r in data:
        ws.append(r)
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + c)].width = w
    for row in ws.iter_rows():
        for cell in row:
            cell.font = Font(name=FONT, size=13, bold=cell.row == 1)
            cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right", readingOrder=2)
            if cell.row == 1:
                cell.fill = HEAD
            elif highlight and cell.column == highlight:
                cell.fill = FILL_ME
    ws.freeze_panes = "B2"


def main():
    d, out = sys.argv[1], sys.argv[2]
    wb = Workbook()
    ws = wb.active
    ws.title = "Adjudication"
    adj = rows(f"{d}/adjudication.csv")
    sheet(ws, ["id", "text", "annotator_1", "annotator_2", "tokens"],
          [[r["id"], r["text"], r["annotator_1"], r["annotator_2"], r.get("tokens", "")] for r in adj],
          [11, 45, 45, 45, 45], highlight=5)

    ws2 = wb.create_sheet("How to fill")
    sheet(ws2, ["Instructions"], [
        ["Column E (tokens, yellow): write the agreed segmentation of the sentence."],
        ["Separate tokens with | . Write a multi-word unit with a normal space inside it, e.g.  اللہ تعالی | شہید"],
        ["You may copy column C or D into E and edit it. Every letter of the sentence must appear exactly once, in order."],
        ["Leave E empty to keep the sentence out of the gold standard."],
        ["Save the file as adjudicated.xlsx and send it back."],
    ], [110])

    ws3 = wb.create_sheet("Excluded (info)")
    prob = rows(f"{d}/annotation_problems.csv")
    sheet(ws3, ["id", "reason", "text", "annotator_1", "annotator_2"],
          [[r["id"], r["reason"], r["text"], r["a1"], r["a2"]] for r in prob], [11, 30, 60, 60, 60])
    wb.save(out)
    print(f"wrote {out}: {len(adj)} to adjudicate, {len(prob)} excluded")


if __name__ == "__main__":
    main()
