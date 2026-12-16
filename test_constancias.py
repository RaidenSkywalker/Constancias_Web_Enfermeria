"""Pruebas rápidas. Ejecuta:  python test_constancias.py   (o:  pytest -q)

No necesitan WeasyPrint ni internet: el PDF se simula para probar todo lo demás.
"""
import io
import re
import zipfile

import pandas as pd

import constancias_generar as cg

# El PDF real se prueba en tu entorno; aquí solo se simula para no depender de WeasyPrint.
cg.generar_pdf_bytes = lambda html_renderizado, base_url=None: b"%PDF-simulado " + html_renderizado.encode()[:40]

EVENTO = {"NOMBRE_EVENTO": "Coloquio de Investigación", "FECHA_EVENTO": "1 de septiembre de 2026",
          "FECHA_EMISION": "Culiacán, Sinaloa, martes 1 de septiembre de 2026"}
HTML = cg.cargar_plantilla_default()[0]


def _analizar(csv_texto: str, codificacion="utf-8"):
    enc, reg = cg.cargar_registros_desde_bytes(csv_texto.encode(codificacion), "lista.csv")
    return cg.analizar_registros(reg, cg.mapear_columnas(enc))


def test_csv_punto_y_coma_y_acentos():
    texto = "Nombre(s);Rol;Folio;Correo electrónico\nAna Pérez;Ponente;F-1;ana@x.com\nLuis Soto;Asistente;F-2;l@x.com\n"
    for codificacion in ("utf-8-sig", "cp1252"):
        a = _analizar(texto, codificacion)
        assert not a["bloqueantes"], a
        assert [p["nombre"] for p in a["personas"]] == ["Ana Pérez", "Luis Soto"]
        assert a["personas"][0]["rol"] == "Ponente"


def test_sin_columna_rol_bloquea():
    a = _analizar("Nombre,Correo\nAna,a@x.com\n")
    assert a["bloqueantes"] and "Rol" in a["bloqueantes"][0]
    assert a["personas"] == []


def test_filas_incompletas_y_folios():
    a = _analizar("Nombre,Rol,Folio\nAna,Ponente,A-1\n,Asistente,A-2\nLuis,,A-3\nMaría,Asistente,A-1\nPedro,Asistente,\n")
    nombres = [p["nombre"] for p in a["personas"]]
    assert nombres == ["Ana", "María", "Pedro"]
    textos = " | ".join(a["avisos"])
    assert "sin nombre" in textos and "fila 3" in textos      # fila de Excel (encabezado = 1)
    assert "sin rol" in textos and "fila 4" in textos
    assert "repetido" in textos
    assert a["personas"][2]["folio"].startswith(cg.PREFIJO_FOLIO + "-")
    assert a["roles"] == {"Asistente": 2, "Ponente": 1}


def test_lista_vacia_y_limite():
    assert _analizar("Nombre,Rol\n")["bloqueantes"]
    enc = ["Nombre", "Rol"]
    reg = [{"Nombre": f"P{i}", "Rol": "X"} for i in range(cg.MAX_REGISTROS + 1)]
    assert cg.analizar_registros(reg, cg.mapear_columnas(enc))["bloqueantes"]


def test_excel_y_plantilla_de_ejemplo():
    enc, reg = cg.cargar_registros_desde_bytes(cg.generar_plantilla_excel(), "ejemplo.xlsx")
    a = cg.analizar_registros(reg, cg.mapear_columnas(enc))
    assert not a["bloqueantes"] and len(a["personas"]) == 2


def test_folio_con_ceros_se_conserva():
    buf = io.BytesIO()
    pd.DataFrame({"Nombre": ["Ana"], "Rol": ["Ponente"], "Folio": ["00123"]}).to_excel(buf, index=False)
    enc, reg = cg.cargar_registros_desde_bytes(buf.getvalue(), "x.xlsx")
    assert cg.analizar_registros(reg, cg.mapear_columnas(enc))["personas"][0]["folio"] == "00123"


def test_descripcion_segura():
    valores = cg._valores_persona("<b>Ana</b> & Co", "Ponente", "F-1", EVENTO)
    out = cg.descripcion_a_html("Hola <strong>{{Nombre_Completo}}</strong> <script>x</script>\n{{ rol }} {{ ''.__class__ }}", valores)
    assert "<strong>" in out and "<script>" not in out
    assert "&lt;b&gt;Ana&lt;/b&gt; &amp; Co" in out          # los datos de la persona se escapan
    assert "Ponente" in out and "''.__class__" in out        # no se ejecuta nada, queda como texto
    assert "<br>" in out


def test_variables_desconocidas():
    assert cg.variables_desconocidas("{{Rol}} {{rool}} {{FECHA_EVENTO}} {{rool}}") == ["{{rool}}"]


def test_render_escapa_y_no_deja_llaves():
    h = cg.renderizar_html(HTML, "F-1", "Ana <script>alert(1)</script> & Co", "Ponente", EVENTO,
                           plantilla_descripcion=cg.DESCRIPCION_PREDETERMINADA)
    assert "<script>" not in h and "Ana &lt;script&gt;" in h
    assert "{{" not in h
    assert "Ponente" in h and "Coloquio de Investigación" in h


def test_titulo_opcional():
    sin = cg.renderizar_html(HTML, "F-1", "Ana", "Ponente", EVENTO, mostrar_titulo=False)
    con = cg.renderizar_html(HTML, "F-1", "Ana", "Ponente", EVENTO, "Reconocimiento", mostrar_titulo=True)
    assert "RECONOCIMIENTO" in con and "RECONOCIMIENTO" not in sin


def test_nombre_largo_reduce_letra():
    assert cg._tam_nombre("Ana") == cg.TAM_NOMBRE_MAX
    assert cg.TAM_NOMBRE_MIN <= cg._tam_nombre("X" * 60) < cg.TAM_NOMBRE_MAX
    assert cg._tam_nombre("X" * 500) == cg.TAM_NOMBRE_MIN


def test_zip_nombres_seguros_y_sin_pisarse():
    personas = [
        {"fila": 2, "nombre": "Ana Pérez", "rol": "Ponente", "folio": "../../etc/pass"},
        {"fila": 3, "nombre": "Ana Pérez", "rol": "Ponente", "folio": "A-1"},
        {"fila": 4, "nombre": "Ana Pérez", "rol": "Ponente", "folio": "A-1"},
        {"fila": 5, "nombre": "José Ñandú", "rol": "Asistente", "folio": "A/2"},
    ]
    data, nombre_zip, generadas, errores = cg.generar_zip_constancias(personas, HTML, EVENTO)
    assert generadas == 4 and not errores
    assert nombre_zip == "Constancias_Coloquio_de_Investigaci_n.zip" or nombre_zip.startswith("Constancias_Coloquio")
    nombres = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert len(set(n.lower() for n in nombres)) == 4
    assert all(".." not in n and n.count("/") == 1 for n in nombres), nombres


def test_errores_por_fila_no_detienen_el_lote():
    original = cg.generar_pdf_bytes
    def a_veces_falla(h, base_url=None):
        if "Falla" in h:
            raise RuntimeError("boom")
        return b"%PDF"
    cg.generar_pdf_bytes = a_veces_falla
    try:
        personas = [{"fila": 2, "nombre": "Falla", "rol": "X", "folio": "1"},
                    {"fila": 3, "nombre": "Bien", "rol": "X", "folio": "2"}]
        _, _, generadas, errores = cg.generar_zip_constancias(personas, HTML, EVENTO)
        assert generadas == 1 and len(errores) == 1 and "Fila 2" in errores[0]
    finally:
        cg.generar_pdf_bytes = original


def test_fondo_cmyk_se_vuelve_rgb_y_liviano():
    from PIL import Image
    ruta = cg.ruta_fondo_local()
    assert ruta
    original = open(ruta, "rb").read()
    datos, mime = cg.preparar_fondo(original)
    img = Image.open(io.BytesIO(datos))
    assert img.mode == "RGB" and mime == "image/jpeg" and max(img.size) <= cg.MAX_LADO_FONDO
    assert len(datos) < len(original) / 3


def test_firmas_transparentes():
    from PIL import Image
    for lado in ("izq", "der"):
        png = cg.preparar_firma(open(cg.ruta_firma_local(lado), "rb").read())
        img = Image.open(io.BytesIO(png))
        assert img.mode == "RGBA"
        assert img.getchannel("A").getextrema()[0] == 0          # hay zonas transparentes
        assert img.getpixel((0, 0))[3] == 0                      # la esquina (antes blanca) es transparente


def test_firmas_en_el_html():
    png = cg.preparar_firma(open(cg.ruta_firma_local("izq"), "rb").read())
    con = cg.renderizar_html(HTML, "F", "Ana", "X", EVENTO, firmas={"izq": png, "der": png, "subir": 1, "escala": 110})
    sin = cg.renderizar_html(HTML, "F", "Ana", "X", EVENTO)
    assert con.count('class="firma"') == 2 and 'class="firma"' not in sin


def test_fondo_en_el_html():
    h = cg.renderizar_html(HTML, "F", "Ana", "X", EVENTO, fondo=(b"abc", "image/jpeg"))
    assert "data:image/jpeg;base64," in h and "fondo_constancia.jpg" not in h
    h2 = cg.renderizar_html(HTML, "F", "Ana", "X", EVENTO, fondo=None)
    assert "background-image: none" in h2
    # plantilla sin background-image: se agrega
    h3 = cg.renderizar_html("<html><head></head><body>{{Nombre_Completo}}</body></html>", "F", "Ana", "X", EVENTO, fondo=(b"abc", "image/png"))
    assert "data:image/png;base64," in h3


def test_fecha_hoy():
    assert re.match(r"Culiacán, Sinaloa, \w+ \d{1,2} de \w+ de \d{4}$", cg.fecha_hoy_es())


def test_sanitizar():
    assert cg.sanitizar_nombre("../../x/y") == "x_y"
    assert cg.sanitizar_nombre("Año Ñu", "d") == "Ano_Nu"
    assert cg.sanitizar_nombre("UAS-001", "d", permitir="-") == "UAS-001"
    assert cg.sanitizar_nombre("///", "vacio") == "vacio"


def test_imagenes_de_varios_tipos():
    from PIL import Image

    def a_bytes(img, fmt):
        b = io.BytesIO(); img.save(b, fmt); return b.getvalue()

    for modo in ("L", "RGB", "P", "CMYK"):
        datos, mime = cg.preparar_fondo(a_bytes(Image.new(modo, (300, 200)), "PNG" if modo in "LP" else "JPEG"))
        assert Image.open(io.BytesIO(datos)).mode == "RGB" and mime == "image/jpeg", modo
    datos, mime = cg.preparar_fondo(a_bytes(Image.new("RGBA", (50, 50), (0, 0, 0, 0)), "PNG"))
    assert mime == "image/png"
    grande, _ = cg.preparar_fondo(a_bytes(Image.new("RGB", (6000, 4000)), "JPEG"))
    assert max(Image.open(io.BytesIO(grande)).size) == cg.MAX_LADO_FONDO


def test_firma_ya_transparente_y_firma_en_blanco():
    from PIL import Image
    t = Image.new("RGBA", (100, 40), (0, 0, 0, 0))
    t.putpixel((50, 20), (0, 0, 255, 255))
    b = io.BytesIO(); t.save(b, "PNG")
    out = Image.open(io.BytesIO(cg.preparar_firma(b.getvalue())))
    assert out.mode == "RGBA" and out.size[0] < 100                   # se recortó al trazo
    blanco = io.BytesIO(); Image.new("RGB", (80, 30), "white").save(blanco, "PNG")
    cg.preparar_firma(blanco.getvalue())                              # no debe fallar


def test_csv_de_una_sola_columna_y_hoja_vacia():
    enc, reg = cg.cargar_registros_desde_bytes(b"Nombre\nAna\nLuis\n", "x.csv")
    assert enc == ["Nombre"] and len(reg) == 2
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame().to_excel(w, sheet_name="Vacia", index=False)
        pd.DataFrame({"Nombre": ["Ana"], "Rol": ["X"]}).to_excel(w, sheet_name="Datos", index=False)
    enc, reg = cg.cargar_registros_desde_bytes(buf.getvalue(), "x.xlsx")
    assert enc == ["Nombre", "Rol"] and len(reg) == 1                 # usa la primera hoja con datos


def test_formato_no_soportado_y_archivo_danado():
    for nombre, datos in (("x.txt", b"hola"), ("x.xlsx", b"esto no es un excel")):
        try:
            cg.cargar_registros_desde_bytes(datos, nombre)
        except ValueError as exc:
            assert str(exc)
        else:
            raise AssertionError("debió fallar con un mensaje claro")


if __name__ == "__main__":
    pruebas = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    fallos = 0
    for nombre, funcion in pruebas:
        try:
            funcion()
            print("OK   ", nombre)
        except Exception as exc:  # noqa: BLE001
            fallos += 1
            print("FALLA", nombre, "->", repr(exc))
    print(f"\n{len(pruebas) - fallos}/{len(pruebas)} pruebas correctas")
    raise SystemExit(1 if fallos else 0)
