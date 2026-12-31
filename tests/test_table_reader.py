"""Tablas XLSX y CSV: los valores salen como se ven en Excel y los archivos hostiles se rechazan."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from src.processors.excel_format import Regional, display_number
from src.processors.table_reader import read_table
from src.processors import table_reader

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FORMATS = {164: "00000000", 165: '[$-280A]d" de "mmmm" de "yyyy', 166: '"S/" #,##0.00'}


def workbook(path: Path, sheets: dict[str, str], strings: str = "", hidden=(), date1904=False) -> Path:
    """Los estilos son: 0 general, 1 ocho cifras, 2 fecha escrita, 3 moneda, 4 fecha corta."""
    names = list(sheets)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("_rels/.rels", f'<Relationships><Relationship Id="r1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", f'<workbook {MAIN}><workbookPr date1904="{int(date1904)}"/><sheets>' + "".join(
            f'<sheet name="{name}" sheetId="{i}" r:id="s{i}"{" state=\"hidden\"" if name in hidden else ""}/>' for i, name in enumerate(names)) + "</sheets></workbook>")
        archive.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="s{i}" Type="{REL}/worksheet" Target="{"/xl/" if i else ""}worksheets/hoja{i}.xml"/>' for i in range(len(names)))
            + f'<Relationship Id="t" Type="{REL}/sharedStrings" Target="sharedStrings.xml"/><Relationship Id="e" Type="{REL}/styles" Target="styles.xml"/></Relationships>')
        archive.writestr("xl/sharedStrings.xml", f"<sst {MAIN}>{strings}</sst>")
        escaped = {key: code.replace('"', "&quot;") for key, code in FORMATS.items()}
        archive.writestr("xl/styles.xml", f"<styleSheet {MAIN}><numFmts>" + "".join(f'<numFmt numFmtId="{key}" formatCode="{code}"/>' for key, code in escaped.items())
                         + '</numFmts><cellStyleXfs><xf numFmtId="9"/></cellStyleXfs><cellXfs>' + "".join(f'<xf numFmtId="{key}"/>' for key in (0, 164, 165, 166, 14)) + "</cellXfs></styleSheet>")
        for i, name in enumerate(names):
            archive.writestr(f"xl/worksheets/hoja{i}.xml", f"<worksheet {MAIN}><sheetData>{sheets[name]}</sheetData></worksheet>")
    return path


class TableTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def read(self, sheets, sheet=None, **options):
        return read_table(workbook(self.root / "tabla.xlsx", sheets, **options), sheet, Regional())

    def test_every_kind_of_cell(self):
        strings = '<si><t>Nombre</t></si><si><r><t>Ana </t></r><r><t>Pérez</t></r><rPh sb="0" eb="1"><t>oculto</t></rPh></si>'
        table = self.read({"Datos": (
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>DNI</t></is></c></row>'
            '<row r="3"><c r="A3" t="s"><v>1</v></c><c r="C3" s="1"><v>1234567</v></c><c r="D3" s="2"><v>45356</v></c><c r="E3" s="3"><v>1500.5</v></c>'
            '<c r="F3" t="b"><v>1</v></c><c r="G3" t="str"><f>A3&amp;"x"</f><v>calculado</v></c><c r="H3" s="4"><v>45356</v></c></row>'
            '<row r="4"><c r="A4" t="e"><v>#N/A</v></c><c r="B4"><f>1+1</f></c><c r="C4"><v>7</v></c></row><row r="5"><c r="A5" s="1"/></row>')}, strings=strings)
        self.assertEqual(table.rows, [
            (1, ["Nombre", "", "DNI"]),
            (3, ["Ana Pérez", "", "01234567", "5 de marzo de 2024", "S/ 1,500.50", "VERDADERO", "calculado", "05/03/2024"]),
            (4, ["", "", "7"]),
        ])
        self.assertEqual(table.broken, {(4, 0), (4, 1)})

    def test_sheets(self):
        cell = '<row r="1"><c r="A1" t="inlineStr"><is><t>{}</t></is></c></row>'
        sheets = {"Oculta": cell.format("o"), "Uno": cell.format("1"), "Dos": cell.format("2")}
        table = self.read(sheets, hidden=("Oculta",))
        self.assertEqual((table.sheets, table.sheet, table.rows), (["Uno", "Dos"], "Uno", [(1, ["1"])]))
        self.assertEqual(self.read(sheets, "dos").rows, [(1, ["2"])])
        with self.assertRaisesRegex(ValueError, "Tres"):
            self.read(sheets, "Tres")

    def test_dates_since_1904(self):
        self.assertEqual(self.read({"H": '<row r="1"><c r="A1" s="4"><v>0</v></c></row>'}, date1904=True).rows, [(1, ["01/01/1904"])])

    def test_number_formats(self):
        for raw, code, expected in (
            ("45356.5", "yyyy-mm-dd hh:mm:ss", "2024-03-05 12:00:00"), ("60", "dd/mm/yyyy", "29/02/1900"), ("0.256", "0.0%", "25.6%"), ("1.5", "[h]:mm", "36:00"),
            ("-1234.5", "#,##0.00;[Red](#,##0.00)", "(1,234.50)"), ("987654321", "000-000-000", "987-654-321"), ("0.30000000000000004", "General", "0.3"),
            ("20123456789012", "General", "20123456789012"), ("2.5", "0", "3"), ("5", '0" años"', "5 años"), ("45356.75", "d-mmm-yy h:mm AM/PM", "5-mar-24 6:00 PM"),
        ):
            with self.subTest(code=code):
                self.assertEqual(display_number(raw, 170, code), expected)
        self.assertEqual(display_number("1234.5", 4, None, False, Regional(",", ".")), "1.234,50")

    def test_csv_encodings_and_separators(self):
        text = "Nombre;Código;Monto\nMuñoz, Ana;00123;1,50\n;;\n\"Dos\nlíneas\";7;2,00\n"
        expected = [(1, ["Nombre", "Código", "Monto"]), (2, ["Muñoz, Ana", "00123", "1,50"]), (4, ["Dos\nlíneas", "7", "2,00"])]
        for encoding in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
            for separator in (";", "\t"):
                with self.subTest(encoding=encoding, separator=separator):
                    path = self.root / "tabla.csv"
                    path.write_bytes(text.replace(";", separator).encode(encoding))
                    self.assertEqual(read_table(path).rows, expected)
        path.write_text('sep=,\nA,B\n1,"x;y;z"\n', encoding="utf-8")
        self.assertEqual(read_table(path).rows, [(2, ["A", "B"]), (3, ["1", "x;y;z"])])

    def test_hostile_or_foreign_files(self):
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
        path = workbook(self.root / "x.xlsx", {"H": ""})
        for prefix, encoding in ((bomb, "utf-8"), ('<?xml version="1.0" encoding="utf-16"?>' + bomb, "utf-16")):
            hostile = self.root / "hostil.xlsx"
            with zipfile.ZipFile(path) as source, zipfile.ZipFile(hostile, "w") as target:
                for name in source.namelist():
                    data = source.read(name)
                    target.writestr(name, (prefix + data.decode()).encode(encoding) if "hoja0" in name else data)
            with self.assertRaisesRegex(ValueError, "no son seguras"):
                read_table(hostile)
        limit, table_reader.MAX_PART = table_reader.MAX_PART, 5000
        try:
            with self.assertRaisesRegex(ValueError, "demasiado grande"):
                self.read({"H": " " * 1_000_000})
        finally:
            table_reader.MAX_PART = limit
        for content, message in ((b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600), "contraseña"), (b"hola", "dañada")):
            path.write_bytes(content)
            with self.assertRaisesRegex(ValueError, message):
                read_table(path)
        with self.assertRaisesRegex(ValueError, "xls"):
            read_table(self.root / "vieja.xls")


if __name__ == "__main__":
    unittest.main()
