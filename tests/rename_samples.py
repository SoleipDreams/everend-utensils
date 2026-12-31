"""Documentos inventados para probar el reconocimiento de su tipo, fecha, número y emisor."""

from pathlib import Path

import fitz


def ruc(prefix: str) -> str:
    """RUC inventado con la cifra de control correcta, a partir de sus diez primeras cifras."""
    rest = 11 - sum(int(digit) * weight for digit, weight in zip(prefix, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return prefix + str(rest % 10)


SELLER, BUYER, PERSON = ruc("2099999901"), ruc("2099999902"), ruc("1099999903")

# Cada línea: x, y, texto y, si no es 10, tamaño.
SAMPLES: dict[str, list[tuple]] = {
    "factura": [
        (50, 60, "COMERCIAL EJEMPLO ANDINO S.A.C.", 13), (50, 76, "Av. Inventada 123 - Lima"), (50, 90, "Telf. 01 555 0100"),
        (380, 55, f"R.U.C. N° {SELLER}", 12), (380, 75, "FACTURA ELECTRÓNICA", 13), (380, 95, "F001-00012345", 12),
        (50, 140, "Fecha de Emisión"), (150, 140, ": 05/03/2024"), (300, 140, "Fecha de Vencimiento: 04/04/2024"),
        (50, 155, "Señor(es)"), (150, 155, ": DISTRIBUIDORA FICTICIA S.R.L."), (50, 170, "RUC"), (150, 170, f": {BUYER}"), (50, 185, "Dirección"), (150, 185, ": Jr. Imaginario 456"),
        (50, 220, "Cantidad"), (150, 220, "Descripción"), (450, 220, "Importe"), (50, 240, "2"), (150, 240, "Silla de madera"), (450, 240, "200.00"),
        (350, 300, "Op. Gravada"), (450, 300, "S/ 200.00"), (350, 315, "IGV 18%"), (450, 315, "S/ 36.00"), (350, 330, "Importe Total"), (450, 330, "S/ 236.00"),
        (50, 400, "Representación impresa de la factura electrónica. Consulte en sunat.gob.pe"),
    ],
    "boleta": [
        (200, 50, "BODEGA INVENTADA E.I.R.L.", 12), (200, 66, f"RUC {SELLER}"), (200, 90, "BOLETA DE VENTA ELECTRÓNICA", 11), (200, 106, "B002 - 778"),
        (50, 140, "Fecha: 17/11/2023 10:32"), (50, 155, "Cliente: Ana Prueba"), (50, 170, "DNI: 00000001"), (50, 200, "1 Arroz 5kg"), (300, 200, "22.50"), (50, 230, "TOTAL S/ 22.50"),
    ],
    "honorarios": [
        (50, 60, "BRUNO FICTICIO EJEMPLO", 12), (50, 76, "Servicios de diseño"), (370, 55, f"R.U.C. {PERSON}"), (370, 72, "RECIBO POR HONORARIOS ELECTRÓNICO", 9), (370, 88, "Nro: E001-45"),
        (50, 130, "Recibí de: COMERCIAL EJEMPLO ANDINO S.A.C."), (50, 146, f"Identificado con RUC número {SELLER}"), (50, 162, "La suma de: MIL Y 00/100 SOLES"), (50, 178, "Por concepto de: Diseño de un logotipo"),
        (50, 210, "Fecha de emisión 9 de Setiembre del 2024"), (50, 240, "Total por honorarios: 1000.00"),
    ],
    "contrato": [
        (120, 70, "CONTRATO DE LOCACIÓN DE SERVICIOS", 14),
        (60, 110, "Conste por el presente documento el contrato que celebran de una parte Comercial Ejemplo"), (60, 124, f"Andino S.A.C., con RUC {SELLER}, a quien se denominará EL COMITENTE, y de la"),
        (60, 138, "otra parte Bruno Ficticio Ejemplo, con DNI 00000002, según la Ley 99999 del 12/05/1998."), (60, 170, "CLÁUSULA PRIMERA: Las partes acuerdan el servicio."),
        (60, 400, "Firmado en Lima, a los 15 días del mes de enero de 2025."),
    ],
    "constancia": [
        (220, 60, "UNIVERSIDAD INVENTADA DEL SUR", 12), (230, 110, "CONSTANCIA DE ESTUDIOS", 18), (60, 170, "El director hace constar que Ana Prueba cursó el ciclo 2023-II."), (60, 184, "Se expide a solicitud de la interesada."), (330, 260, "Arequipa, 3 de julio de 2024"),
    ],
    "estado": [
        (50, 50, "Banco de Crédito del Perú", 12), (50, 80, "ESTADO DE CUENTA", 15), (50, 110, "Periodo: del 01/06/2024 al 30/06/2024"), (50, 130, "Titular: ANA PRUEBA"),
        (50, 170, "Saldo anterior"), (300, 170, "100.00"), (50, 190, "02/06/2024"), (150, 190, "Abono"), (300, 190, "50.00"), (50, 210, "Saldo final"), (300, 210, "150.00"),
    ],
    "carta": [
        (350, 60, "Lima, 20 de febrero de 2024"), (60, 100, "Señores"), (60, 114, "Comercial Ejemplo Andino S.A.C."), (60, 128, "Presente.-"), (60, 160, "De nuestra consideración:"),
        (60, 190, "Por medio de la presente solicitamos una cotización de sus productos."), (60, 240, "Atentamente,"), (60, 300, "Bruno Ficticio"),
    ],
    "invoice": [
        (50, 60, "Example Widgets Ltd", 13), (420, 60, "INVOICE", 20), (400, 90, "Invoice Number"), (490, 90, "INV-2024-0042"), (400, 105, "Issue date"), (490, 105, "March 4, 2024"), (400, 120, "Due date"), (490, 120, "April 3, 2024"),
        (50, 140, "Bill to"), (50, 155, "Imaginary Shop Inc"), (50, 170, "12 Nowhere Street"), (50, 220, "Description of the service with your order"), (450, 220, "$100.00"), (400, 260, "Amount due"), (480, 260, "$100.00"),
    ],
    "receipt": [(50, 60, "Example Coffee LLC", 13), (50, 90, "RECEIPT", 16), (50, 110, "Receipt No: 8831"), (50, 125, "Date paid: 2024-08-09"), (50, 150, "Thank you for your visit and the tip"), (50, 170, "Total $4.50")],
    "agreement": [
        (180, 70, "SERVICE AGREEMENT", 16), (60, 110, "This agreement is made between the parties listed below, hereinafter the Client and the Provider."), (60, 130, "Signed on 02/03/2024 by the parties."),
    ],
    "nada": [(60, 100, "Receta de la abuela"), (60, 120, "Mezclar la harina con el azúcar y hornear una hora.")],
}


def sample(folder: Path, key: str, name: str = "") -> Path:
    path = folder / f"{name or key}.pdf"
    with fitz.open() as document:
        page = document.new_page()
        font = fitz.Font("helv")
        writer = fitz.TextWriter(page.rect)
        for x, y, text, *size in SAMPLES[key]:
            writer.append((x, y), text, font=font, fontsize=size[0] if size else 10)
        writer.write_text(page)
        document.save(str(path))
    return path


def scanned(source: Path, target: Path) -> Path:
    with fitz.open(str(source)) as document, fitz.open() as result:
        for page in document:
            result.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, pixmap=page.get_pixmap(dpi=200, alpha=False))
        result.save(str(target))
    return target
