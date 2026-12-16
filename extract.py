"""Extract bounded document excerpts in a child process without executing macros."""

from io import BytesIO
from zipfile import ZipFile
from defusedxml.ElementTree import fromstring
import sys, re


def parse(ext, data):
    if ext == "pdf":
        from pypdf import PdfReader

        doc = PdfReader(BytesIO(data))
        return "\n".join(
            (doc.pages[i].extract_text() or "")[:16000]
            for i in range(min(8, len(doc.pages)))
        )
    with ZipFile(BytesIO(data)) as z:
        if (
            len(z.infolist()) > 2000
            or sum(i.file_size for i in z.infolist()) > 32000000
        ):
            raise ValueError()

        def xml(path):
            return fromstring(z.read(path))

        def text(node):
            return " ".join(t.text or "" for t in node.findall(".//{*}t"))[:1000]

        if ext == "docx":
            return "\n".join(
                text(p) for p in xml("word/document.xml").iterfind(".//{*}p")
            )
        strings = (
            [text(s) for s in xml("xl/sharedStrings.xml")]
            if "xl/sharedStrings.xml" in z.namelist()
            else []
        )
        from datetime import date, timedelta

        epoch = date(1899, 12, 30)
        if "xl/workbook.xml" in z.namelist():
            props = xml("xl/workbook.xml").find("{*}workbookPr")
            if props is not None and props.get("date1904") in ("1", "true"):
                epoch = date(1904, 1, 1)
        dates = set()
        if "xl/styles.xml" in z.namelist():
            styles = xml("xl/styles.xml")
            fmts = {
                n.get("numFmtId"): n.get("formatCode", "")
                for n in styles.findall("./{*}numFmts/{*}numFmt")
            }
            for i, fmt in enumerate(styles.findall("./{*}cellXfs/{*}xf")):
                key = fmt.get("numFmtId", "0")
                code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", fmts.get(key, ""))
                if int(key) in {14, 15, 16, 17, 22} or re.search("yy|dd", code, re.I):
                    dates.add(str(i))
        lines = []
        for path in sorted(
            n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+.xml", n)
        )[:12]:
            week_column = None
            date_columns = set()
            for row in xml(path).iterfind(".//{*}row"):
                cells = {}
                for i, c in enumerate(row.findall("{*}c")[:40]):
                    col = re.sub(r"\d", "", c.get("r", "")) or str(i)
                    v = c.findtext("{*}v") or ""
                    if c.get("t") == "s" and v.isdigit():
                        v = strings[int(v)]
                    v = " ".join((v or text(c)).split())[:240]
                    if re.fullmatch(r"(?:week|wk)(?:\s*(?:no\.?|number|#))?", v, re.I):
                        week_column = col
                    if re.fullmatch(
                        r"(?:(?:start|end|due|target|planned|completion)\s+)?date",
                        v,
                        re.I,
                    ):
                        date_columns.add(col)
                    if (
                        (col in date_columns or c.get("s") in dates)
                        and c.get("t", "n") == "n"
                        and re.fullmatch(r"\d{1,6}(?:\.\d+)?", v)
                    ):
                        v = (epoch + timedelta(days=int(float(v)))).isoformat()
                    if v:
                        cells[col] = v
                if week_column in cells and re.fullmatch(
                    r"\d{1,3}(?:\.0+)?", cells[week_column]
                ):
                    cells[week_column] = "Week " + str(int(float(cells[week_column])))
                if cells:
                    lines.append(" · ".join(cells.values()))
                if len(lines) >= 500:
                    return "\n".join(lines)
        return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.buffer.write(
        parse(sys.argv[1], sys.stdin.buffer.read())[:24000].encode("utf8", "replace")
    )
