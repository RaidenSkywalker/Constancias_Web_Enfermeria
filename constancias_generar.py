"""Lógica del generador de constancias (no depende de Streamlit).

Flujo: leer lista (CSV/Excel) -> revisar filas -> rellenar plantilla HTML -> PDF -> ZIP.
El rol de cada persona SIEMPRE se toma de la columna "Rol" del archivo.
"""
from __future__ import annotations

import base64
import html
import io
import re
import unicodedata
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

import pandas as pd

# ============================================================
# CONFIGURACIÓN (lo único que normalmente se edita)
# ============================================================
BASE_DIR = Path(__file__).resolve().parent

EXTENSIONES_DATOS = (".csv", ".xlsx", ".xls")
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png")

ARCHIVO_PLANTILLA_PREFERIDO = "Constancias.html"
ARCHIVO_FONDO_PREFERIDO = "fondo_constancia.jpg"
ARCHIVO_FIRMA_IZQ = "Dr_Jesus_Garay.jpeg"
ARCHIVO_FIRMA_DER = "Dr_Joel_Tirado.jpeg"

# Se agrego una nueva configuracion
CONFIG_DOCUMENTOS = {
    "Constancias": {"prefijo_salida": "Constancias", "titulo": "CONSTANCIA"},
    "Reconocimiento": {"prefijo_salida": "Reconocimiento", "titulo": "RECONOCIMIENTO"},
    # Se agrego "Reconocimiento Ponecia"
    "Reconocimiento de Ponencia": {"prefijo_salida": "ReconocimientoPonencia", "titulo": "RECONOCIMIENTO DE PONENCIA"},
}
CATEGORIAS_DOCUMENTO = list(CONFIG_DOCUMENTOS.keys())

DATOS_EVENTO = {"NOMBRE_EVENTO": "", "FECHA_EVENTO": "", "FECHA_EMISION": ""}

DESCRIPCION_PREDETERMINADA = (
    "Por su destacada participación como <strong>{{Rol}}</strong> en el "
    "<strong>{{NOMBRE_EVENTO}}</strong>, celebrado el día {{FECHA_EVENTO}} "
    "en la Universidad Autónoma de Sinaloa."
)

PREFIJO_FOLIO = "UAS"            # folio automático: UAS-001, UAS-002...
CIUDAD_EMISION = "Culiacán, Sinaloa"
ZONA_HORARIA = "America/Mazatlan"

MAX_REGISTROS = 500              # tope por lote (cada PDF pesa y usa memoria)
MAX_LADO_FONDO = 2400            # px; ~220 dpi en carta horizontal
CALIDAD_JPEG = 88
LARGO_NOMBRE_NORMAL = 38         # a partir de aquí se reduce la letra del nombre
TAM_NOMBRE_MAX, TAM_NOMBRE_MIN = 26.0, 18.0
LARGO_DESCRIPCION_AVISO = 400    # caracteres; más de esto puede encimarse con la fecha

# Posición de las firmas (en % de la hoja). Solo se usan si se activan.
FIRMA_ANCHO_IZQ, FIRMA_ANCHO_DER = 24.0, 25.0
FIRMA_BASE_IZQ, FIRMA_BASE_DER = 26.9, 27.4   # distancia de la línea al borde inferior
FIRMA_MARGEN_IZQ, FIRMA_MARGEN_DER = 7.5, 6.5

CAMPOS_ESPERADOS = {
    "nombre_completo": ["nombrecompleto", "nombre", "nombres", "nombredelparticipante",
                        "nombreyapellidos", "participante"],
    "rol": ["rol", "tipoderol", "tipodeconstancia", "funcion"],
    "folio_constancia": ["folioconstancia", "folio", "foliodeconstancia"],
    "correo": ["correo", "email", "correoelectronico", "mail"],
}

# Variables que se pueden escribir como {{Nombre}} en la descripción
VARIABLES_DESCRIPCION = ["Nombre_Completo", "Rol", "Folio_Constancia",
                         "NOMBRE_EVENTO", "FECHA_EVENTO", "FECHA_EMISION"]

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

_RE_VARIABLE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


# ============================================================
# TEXTO Y NOMBRES
# ============================================================
def normalizar(texto) -> str:
    """'Correo electrónico' -> 'correoelectronico' (sin acentos, espacios ni símbolos)."""
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", t.lower())


def limpiar_texto(valor) -> str:
    return " ".join(str(valor).replace("\u200b", "").split())


def sanitizar_nombre(texto: str, predeterminado: str = "Evento", max_len: int = 80,
                     permitir: str = "") -> str:
    """Convierte texto en un nombre de archivo seguro (sin acentos, '/', '..', etc.)."""
    texto = (texto or "").strip()
    if not texto:
        return predeterminado
    sin_acentos = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    patron = r"[^A-Za-z0-9" + re.escape(permitir) + r"]+"
    limpio = re.sub(patron, "_", sin_acentos).strip("_-")
    return (limpio[:max_len].strip("_-")) or predeterminado


def construir_nombre_salida(categoria_documento: str, nombre_evento: str) -> str:
    preset = CONFIG_DOCUMENTOS.get(categoria_documento, {})
    prefijo = sanitizar_nombre(preset.get("prefijo_salida", categoria_documento), "Constancias", 30)
    evento = sanitizar_nombre(nombre_evento, "Evento", 70)
    return f"{prefijo}_{evento}"


def fecha_hoy_es(ciudad: str = CIUDAD_EMISION) -> str:
    """Ej.: 'Culiacán, Sinaloa, sábado 5 de diciembre de 2026' (hora de Sinaloa)."""
    try:
        from zoneinfo import ZoneInfo
        ahora = datetime.now(ZoneInfo(ZONA_HORARIA))
    except Exception:
        ahora = datetime.now(timezone(timedelta(hours=-7)))
    return f"{ciudad}, {DIAS[ahora.weekday()]} {ahora.day} de {MESES[ahora.month - 1]} de {ahora.year}"


# ============================================================
# ARCHIVOS LOCALES
# ============================================================
def buscar_archivo_compatible(extensiones: tuple, preferido: Optional[str] = None,
                              directorio: Optional[Path] = None,
                              solo_preferido: bool = False) -> Optional[str]:
    """Busca el archivo preferido junto al programa (no depende de la carpeta de ejecución)."""
    carpeta = Path(directorio) if directorio else BASE_DIR
    if preferido:
        ruta = carpeta / preferido
        if ruta.is_file():
            return str(ruta)
    if solo_preferido or not carpeta.is_dir():
        return None
    for ruta in sorted(carpeta.iterdir()):
        if ruta.is_file() and ruta.name.lower().endswith(extensiones):
            return str(ruta)
    return None


def cargar_plantilla_default(ruta: Optional[str] = None) -> tuple:
    ruta_resuelta = ruta if (ruta and Path(ruta).is_file()) else buscar_archivo_compatible(
        (".html",), preferido=ARCHIVO_PLANTILLA_PREFERIDO)
    if not ruta_resuelta:
        raise FileNotFoundError("No se encontró ninguna plantilla .html junto al programa.")
    return Path(ruta_resuelta).read_text(encoding="utf-8"), ruta_resuelta


def ruta_fondo_local() -> Optional[str]:
    return buscar_archivo_compatible(EXTENSIONES_IMAGEN, ARCHIVO_FONDO_PREFERIDO, solo_preferido=True)


def ruta_firma_local(lado: str) -> Optional[str]:
    nombre = ARCHIVO_FIRMA_IZQ if lado == "izq" else ARCHIVO_FIRMA_DER
    return buscar_archivo_compatible(EXTENSIONES_IMAGEN, nombre, solo_preferido=True)


# ============================================================
# LECTURA DE LA LISTA (CSV / EXCEL)
# ============================================================
def _decodificar_csv(contenido: bytes) -> str:
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return contenido.decode("latin-1", errors="replace")


def _detectar_separador(texto: str) -> str:
    primera = next((l for l in texto.splitlines() if l.strip()), "")
    conteo = {c: primera.count(c) for c in (",", ";", "\t", "|")}
    mejor = max(conteo, key=conteo.get)
    return mejor if conteo[mejor] > 0 else ","


def cargar_registros_desde_bytes(contenido: bytes, nombre_archivo: str) -> tuple:
    """Devuelve (encabezados, registros). Todo el contenido se lee como texto limpio."""
    ext = Path(nombre_archivo).suffix.lower()
    try:
        if ext in (".xlsx", ".xls"):
            excel = pd.ExcelFile(io.BytesIO(contenido))
            df = pd.DataFrame()
            for hoja in excel.sheet_names:   # primera hoja que tenga datos
                df = excel.parse(hoja, dtype=str, keep_default_na=False)
                if not df.empty:
                    break
        elif ext == ".csv":
            texto = _decodificar_csv(contenido)
            df = pd.read_csv(io.StringIO(texto), sep=_detectar_separador(texto),
                             dtype=str, keep_default_na=False)
        else:
            raise ValueError(f"Formato '{ext}' no soportado. Usa un archivo .csv, .xlsx o .xls.")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(
            f"No pude leer el archivo. Revisa que no esté dañado ni protegido con contraseña. ({exc})")

    df.columns = [limpiar_texto(c) for c in df.columns]
    # quita columnas sin título y sin datos (restos de Excel)
    vacias = [c for c in df.columns
              if (c == "" or c.lower().startswith("unnamed")) and (df[c].astype(str).str.strip() == "").all()]
    df = df.drop(columns=vacias)
    df = df.apply(lambda col: col.map(limpiar_texto))
    return [str(c) for c in df.columns], df.to_dict(orient="records")


def cargar_registros_desde_ruta(ruta_archivo: str) -> tuple:
    return cargar_registros_desde_bytes(Path(ruta_archivo).read_bytes(), ruta_archivo)


def mapear_columnas(encabezados_reales: list) -> dict:
    normalizados = {}
    for h in encabezados_reales:
        normalizados.setdefault(normalizar(h), h)
    return {clave: next((normalizados[v] for v in variantes if v in normalizados), None)
            for clave, variantes in CAMPOS_ESPERADOS.items()}


def _listar_filas(filas: list, limite: int = 8) -> str:
    texto = ", ".join(str(f) for f in filas[:limite])
    return texto + ("…" if len(filas) > limite else "")


def analizar_registros(registros: list, mapa: dict) -> dict:
    """Revisa la lista y separa personas válidas de problemas.

    Devuelve: personas (válidas), bloqueantes (impiden generar), avisos, info, roles (conteo).
    'fila' es el número de fila tal como se ve en Excel (el encabezado es la fila 1).
    """
    col_nombre, col_rol = mapa.get("nombre_completo"), mapa.get("rol")
    col_folio = mapa.get("folio_constancia")
    res = {"personas": [], "bloqueantes": [], "avisos": [], "info": [], "roles": {}}

    if not col_nombre:
        res["bloqueantes"].append(
            "No encontré la columna del nombre. Ponle como título «Nombre» o «Nombre_Completo» a esa columna.")
    if not col_rol:
        res["bloqueantes"].append(
            "No encontré la columna «Rol». Agrégala (por ejemplo: Ponente, Asistente, Organizador) "
            "y escribe el rol de cada persona.")
    if not registros:
        res["bloqueantes"].append("El archivo no tiene filas con datos.")
    if len(registros) > MAX_REGISTROS:
        res["bloqueantes"].append(
            f"El archivo tiene {len(registros)} filas y el máximo por lote es {MAX_REGISTROS}. "
            "Divide la lista en varios archivos.")
    if res["bloqueantes"]:
        return res

    sin_nombre, sin_rol, folios_auto = [], [], []
    for i, fila in enumerate(registros):
        fila_excel = i + 2
        if not any(str(v).strip() for v in fila.values()):
            continue  # fila totalmente vacía
        nombre = limpiar_texto(fila.get(col_nombre, ""))
        rol = limpiar_texto(fila.get(col_rol, ""))
        folio = limpiar_texto(fila.get(col_folio, "")) if col_folio else ""
        if not nombre:
            sin_nombre.append(fila_excel)
            continue
        if not rol:
            sin_rol.append(fila_excel)
            continue
        if not folio:
            folio = f"{PREFIJO_FOLIO}-{i + 1:03d}"
            folios_auto.append(fila_excel)
        res["personas"].append({"fila": fila_excel, "nombre": nombre, "rol": rol, "folio": folio})

    if sin_nombre:
        res["avisos"].append(
            f"{len(sin_nombre)} fila(s) sin nombre (fila {_listar_filas(sin_nombre)}): no se crearán.")
    if sin_rol:
        res["avisos"].append(
            f"{len(sin_rol)} fila(s) sin rol (fila {_listar_filas(sin_rol)}): no se crearán. "
            "Escribe su rol en el archivo y vuélvelo a subir.")
    if folios_auto:
        if not col_folio:
            res["info"].append(f"Tu archivo no tiene columna de folio: se asignaron folios automáticos "
                               f"({PREFIJO_FOLIO}-001, {PREFIJO_FOLIO}-002…).")
        else:
            res["avisos"].append(f"{len(folios_auto)} fila(s) sin folio (fila {_listar_filas(folios_auto)}): "
                                 "se les asignó uno automático.")

    por_folio = {}
    for p in res["personas"]:
        por_folio.setdefault(p["folio"].lower(), []).append(p)
    for personas_folio in por_folio.values():
        if len(personas_folio) > 1:
            filas = [p["fila"] for p in personas_folio]
            res["avisos"].append(
                f"El folio «{personas_folio[0]['folio']}» está repetido (filas {_listar_filas(filas)}). "
                "Cada constancia debería tener un folio distinto.")

    if not res["personas"]:
        res["bloqueantes"].append("Ninguna fila tiene nombre y rol a la vez, así que no hay nada que generar.")
    res["roles"] = dict(Counter(p["rol"] for p in res["personas"]).most_common())
    return res


# ============================================================
# IMÁGENES (fondo, firmas, QR)
# ============================================================
def preparar_fondo(contenido: bytes) -> tuple:
    """Deja el fondo listo para el PDF: RGB, tamaño razonable y mucho más liviano.

    Convierte CMYK -> RGB (los JPG de imprenta pesan mucho y pueden verse con colores raros),
    corrige la orientación y reduce el tamaño. Devuelve (bytes, mime).
    """
    from PIL import Image, ImageCms, ImageOps

    img = Image.open(io.BytesIO(contenido))
    img.load()
    img = ImageOps.exif_transpose(img)
    con_alfa = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)

    if img.mode == "CMYK":
        convertida = None
        icc = img.info.get("icc_profile")
        if icc:
            try:
                origen = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                convertida = ImageCms.profileToProfile(
                    img, origen, ImageCms.createProfile("sRGB"), outputMode="RGB")
            except Exception:
                convertida = None
        img = convertida or img.convert("RGB")
    elif con_alfa:
        img = img.convert("RGBA")
    else:
        img = img.convert("RGB")

    if max(img.size) > MAX_LADO_FONDO:
        img.thumbnail((MAX_LADO_FONDO, MAX_LADO_FONDO), Image.LANCZOS)

    salida = io.BytesIO()
    if con_alfa:
        img.save(salida, "PNG", optimize=True)
        return salida.getvalue(), "image/png"
    img.save(salida, "JPEG", quality=CALIDAD_JPEG, optimize=True)
    return salida.getvalue(), "image/jpeg"


def preparar_firma(contenido: bytes) -> bytes:
    """Devuelve la firma como PNG transparente y recortada al trazo.

    Si la imagen ya trae transparencia se respeta; si es un JPG con fondo blanco,
    el blanco se vuelve transparente (así no tapa el diseño del fondo).
    """
    import numpy as np
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(contenido))
    img.load()
    img = ImageOps.exif_transpose(img)
    arr = np.asarray(img.convert("RGBA")).astype(np.float32)

    if arr[..., 3].min() >= 250:  # sin transparencia real: quitar el blanco
        rgb = arr[..., :3]
        alfa = np.clip(1.0 - rgb.min(axis=2) / 255.0, 0.0, 1.0)
        alfa[alfa < 0.08] = 0.0
        salida = np.zeros_like(arr)
        m = alfa > 0
        for c in range(3):
            salida[..., c][m] = np.clip((rgb[..., c][m] - 255.0 * (1 - alfa[m])) / alfa[m], 0, 255)
        salida[..., 3] = alfa * 255.0
        arr = salida

    res = Image.fromarray(arr.astype(np.uint8), "RGBA")
    caja = res.getchannel("A").point(lambda v: 255 if v > 10 else 0).getbbox()
    if caja:
        pad = max(2, int(res.width * 0.01))
        l, t, r, b = caja
        res = res.crop((max(l - pad, 0), max(t - pad, 0), min(r + pad, res.width), min(b + pad, res.height)))
    if res.width > 1400:
        res = res.resize((1400, max(1, int(res.height * 1400 / res.width))), Image.LANCZOS)
    buf = io.BytesIO()
    res.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def generar_qr_data_uri(texto: str) -> str:
    """QR generado localmente (sin internet). Si falta la librería 'segno', no pone QR."""
    try:
        import segno
    except ImportError:
        return ""
    qr = segno.make(texto, error="m", micro=False)
    return qr.png_data_uri(scale=12, border=1, dark="#0b2545")


def qr_disponible() -> bool:
    try:
        import segno  # noqa: F401
        return True
    except ImportError:
        return False


def _data_uri(contenido: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(contenido).decode('ascii')}"


# ============================================================
# PLANTILLA Y VARIABLES  (sin Jinja: solo se sustituye {{Nombre}} por su valor)
# ============================================================
def variables_usadas(texto: str) -> set:
    return {normalizar(m) for m in _RE_VARIABLE.findall(texto or "")}


def plantilla_tiene(html_plantilla: str, variable: str) -> bool:
    return normalizar(variable) in variables_usadas(html_plantilla)


def _valores_persona(nombre: str, rol: str, folio: str, datos_evento: dict) -> dict:
    evento = datos_evento.get("NOMBRE_EVENTO") or datos_evento.get("NOMBRE_CURSO", "")
    return {
        "nombrecompleto": nombre, "nombre": nombre, "rol": rol, "tipoconstancia": rol,
        "folio": folio, "folioconstancia": folio,
        "nombreevento": evento, "nombrecurso": evento,
        "fechaevento": datos_evento.get("FECHA_EVENTO", ""),
        "fechaemision": datos_evento.get("FECHA_EMISION", ""),
    }


def variables_desconocidas(texto: str) -> list:
    """Palabras entre {{ }} de la descripción que no existen (por ejemplo, errores de dedo)."""
    validas = set(_valores_persona("", "", "", {}).keys())
    vistas, desconocidas = set(), []
    for m in _RE_VARIABLE.findall(texto or ""):
        if normalizar(m) not in validas and normalizar(m) not in vistas:
            desconocidas.append("{{" + m + "}}")
        vistas.add(normalizar(m))
    return desconocidas


_ETIQUETAS_PERMITIDAS = r"strong|b|em|i|u"


def descripcion_a_html(texto: str, valores: dict) -> str:
    """Descripción -> HTML seguro. Se permiten <strong>, <b>, <em>, <i>, <u> y <br>;
    cualquier otra etiqueta se muestra como texto. Los datos de las personas se escapan."""
    seguro = html.escape(texto or "", quote=False)
    seguro = re.sub(rf"&lt;(/?)({_ETIQUETAS_PERMITIDAS})&gt;", r"<\1\2>", seguro, flags=re.IGNORECASE)
    seguro = re.sub(r"&lt;br\s*/?&gt;", "<br>", seguro, flags=re.IGNORECASE)
    seguro = seguro.replace("\r\n", "\n").replace("\n", "<br>")

    def sustituir(m):
        clave = normalizar(m.group(1))
        return html.escape(str(valores[clave])) if clave in valores else m.group(0)

    return _RE_VARIABLE.sub(sustituir, seguro)


def texto_plano_descripcion(texto: str, valores: dict) -> str:
    sin_etiquetas = re.sub(r"<[^>]+>", "", descripcion_a_html(texto, valores))
    return html.unescape(sin_etiquetas)


def _rellenar(html_plantilla: str, valores_html: dict) -> str:
    def sustituir(m):
        return str(valores_html.get(normalizar(m.group(1)), ""))
    return _RE_VARIABLE.sub(sustituir, html_plantilla)


def _inyectar_fondo(html_plantilla: str, fondo: Optional[tuple]) -> str:
    patron = re.compile(r"background-image\s*:\s*url\([^)]*\)", flags=re.IGNORECASE)
    if not fondo:
        return patron.sub("background-image: none", html_plantilla, count=1)
    uri = _data_uri(*fondo)
    if patron.search(html_plantilla):
        return patron.sub(lambda _: f"background-image: url('{uri}')", html_plantilla, count=1)
    estilo = (f"<style>.cert-container{{background-image:url('{uri}');"
              "background-size:100% 100%;background-repeat:no-repeat;}</style>")
    if "</head>" in html_plantilla:
        return html_plantilla.replace("</head>", estilo + "</head>", 1)
    return estilo + html_plantilla


def _etiquetas_firmas(firmas: Optional[dict]) -> str:
    if not firmas:
        return ""
    subir = float(firmas.get("subir", 0.0))
    escala = float(firmas.get("escala", 100.0)) / 100.0
    partes = []
    if firmas.get("izq"):
        partes.append(
            f'<img class="firma" alt="" src="{_data_uri(firmas["izq"], "image/png")}" '
            f'style="left:{FIRMA_MARGEN_IZQ}%;width:{FIRMA_ANCHO_IZQ * escala:.2f}%;'
            f'bottom:{FIRMA_BASE_IZQ - subir:.2f}%;">')
    if firmas.get("der"):
        partes.append(
            f'<img class="firma" alt="" src="{_data_uri(firmas["der"], "image/png")}" '
            f'style="right:{FIRMA_MARGEN_DER}%;width:{FIRMA_ANCHO_DER * escala:.2f}%;'
            f'bottom:{FIRMA_BASE_DER - subir:.2f}%;">')
    return "".join(partes)


def preparar_base(html_plantilla: str, fondo: Optional[tuple] = None, firmas: Optional[dict] = None) -> str:
    """Parte fija del documento (fondo y firmas). Se calcula una vez por lote."""
    base = _inyectar_fondo(html_plantilla, fondo)
    etiquetas = _etiquetas_firmas(firmas)
    return re.sub(r"\{\{\s*FIRMAS\s*\}\}", lambda _: etiquetas, base)


def _tam_nombre(nombre: str) -> float:
    if len(nombre) <= LARGO_NOMBRE_NORMAL:
        return TAM_NOMBRE_MAX
    return max(TAM_NOMBRE_MIN, TAM_NOMBRE_MAX * LARGO_NOMBRE_NORMAL / len(nombre))


def rellenar_persona(html_base: str, nombre: str, rol: str, folio: str, datos_evento: dict,
                     categoria_documento: str = "Constancias", mostrar_titulo: bool = False,
                     titulo_personalizado: Optional[str] = None,
                     plantilla_descripcion: Optional[str] = None) -> str:
    preset = CONFIG_DOCUMENTOS.get(categoria_documento, CONFIG_DOCUMENTOS["Constancias"])
    valores = _valores_persona(nombre, rol, folio, datos_evento)
    titulo = ""
    if mostrar_titulo:
        titulo = (titulo_personalizado if titulo_personalizado is not None else preset["titulo"]).strip()

    qr = generar_qr_data_uri(folio)
    escapados = {k: html.escape(str(v)) for k, v in valores.items()}
    escapados.update({
        "titulodocumento": html.escape(titulo),
        "textodescripcion": descripcion_a_html(plantilla_descripcion or "", valores),
        "tamnombre": f"{_tam_nombre(nombre):.1f}",
        "qrimg": f'<img class="qr-image" alt="QR" src="{qr}">' if qr else "",
    })
    return _rellenar(html_base, escapados)


def renderizar_html(html_plantilla: str, folio: str, nombre: str, rol: str, datos_evento: dict,
                    categoria_documento: str = "Constancias", mostrar_titulo: bool = False,
                    titulo_personalizado: Optional[str] = None,
                    plantilla_descripcion: Optional[str] = None,
                    fondo: Optional[tuple] = None, firmas: Optional[dict] = None) -> str:
    base = preparar_base(html_plantilla, fondo, firmas)
    return rellenar_persona(base, nombre, rol, folio, datos_evento, categoria_documento,
                            mostrar_titulo, titulo_personalizado, plantilla_descripcion)


# ============================================================
# PDF Y ZIP
# ============================================================
def pdf_disponible() -> Optional[str]:
    """None si WeasyPrint funciona; si no, un mensaje explicando qué falta."""
    try:
        import weasyprint  # noqa: F401
        return None
    except (ImportError, OSError) as exc:
        return ("No se pudo cargar WeasyPrint (el motor que crea los PDF). Revisa requirements.txt y "
                f"packages.txt del proyecto. Detalle: {exc}")


def generar_pdf_bytes(html_renderizado: str, base_url: Optional[str] = None) -> bytes:
    error = pdf_disponible()
    if error:
        raise RuntimeError(error)
    import weasyprint
    return weasyprint.HTML(string=html_renderizado, base_url=str(base_url or BASE_DIR)).write_pdf()


def _nombre_unico(nombre: str, usados: set) -> str:
    base, ext = nombre.rsplit(".", 1)
    candidato, n = nombre, 2
    while candidato.lower() in usados:
        candidato = f"{base}_{n}.{ext}"
        n += 1
    usados.add(candidato.lower())
    return candidato


def generar_zip_constancias(personas: list, html_plantilla: str, datos_evento: dict,
                            categoria_documento: str = "Constancias", mostrar_titulo: bool = False,
                            titulo_personalizado: Optional[str] = None,
                            plantilla_descripcion: Optional[str] = None,
                            fondo: Optional[tuple] = None, firmas: Optional[dict] = None,
                            on_progress: Optional[Callable] = None) -> tuple:
    """Genera un PDF por persona. Devuelve (zip_bytes, nombre_zip, generadas, errores)."""
    html_base = preparar_base(html_plantilla, fondo, firmas)
    nombre_carpeta = construir_nombre_salida(categoria_documento, datos_evento.get("NOMBRE_EVENTO", ""))

    buffer_zip = io.BytesIO()
    generadas, errores, usados = 0, [], set()
    total = len(personas)

    with zipfile.ZipFile(buffer_zip, mode="w", compression=zipfile.ZIP_STORED) as zf:
        for idx, p in enumerate(personas, start=1):
            if on_progress:
                on_progress(idx, total, f"Creando {idx} de {total}: {p['nombre']}")
            try:
                html_final = rellenar_persona(html_base, p["nombre"], p["rol"], p["folio"], datos_evento,
                                              categoria_documento, mostrar_titulo,
                                              titulo_personalizado, plantilla_descripcion)
                pdf_bytes = generar_pdf_bytes(html_final)
                folio_limpio = sanitizar_nombre(p["folio"], f"Folio_{idx}", 40, permitir="-")
                nombre_limpio = sanitizar_nombre(p["nombre"], f"Participante_{idx}", 60)
                archivo = _nombre_unico(f"{folio_limpio}_{nombre_limpio}.pdf", usados)
                zf.writestr(f"{nombre_carpeta}/{archivo}", pdf_bytes)
                generadas += 1
            except Exception as exc:
                errores.append(f"Fila {p.get('fila', idx)} - {p['nombre']}: {exc}")

    return buffer_zip.getvalue(), f"{nombre_carpeta}.zip", generadas, errores


def generar_plantilla_excel() -> bytes:
    """Archivo de ejemplo para descargar y llenar."""
    df = pd.DataFrame({
        "Nombre_Completo": ["María Guadalupe Pérez López", "José Luis Ramírez Soto"],
        "Rol": ["Ponente", "Asistente"],
        "Folio_Constancia": ["UAS-001", "UAS-002"],
        "Correo": ["maria@ejemplo.com", "jose@ejemplo.com"],
    })
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Personas")
        hoja = writer.sheets["Personas"]
        for letra, ancho in zip("ABCD", (34, 16, 18, 28)):
            hoja.column_dimensions[letra].width = ancho
    return buf.getvalue()


# ============================================================
# EJECUCIÓN POR CONSOLA (opcional)
# ============================================================
def procesar_por_consola() -> None:
    ruta_datos = next((str(p) for p in sorted(BASE_DIR.iterdir())
                       if p.suffix.lower() in EXTENSIONES_DATOS), None)
    if not ruta_datos:
        print("Error: no se encontró ningún archivo .csv o .xlsx junto al programa.")
        return
    encabezados, registros = cargar_registros_desde_ruta(ruta_datos)
    analisis = analizar_registros(registros, mapear_columnas(encabezados))
    for mensaje in analisis["bloqueantes"] + analisis["avisos"]:
        print("Aviso:", mensaje)
    if analisis["bloqueantes"]:
        return

    categoria = input(f"Tipo de documento [{' / '.join(CATEGORIAS_DOCUMENTO)}] (Enter = Constancias): ").strip()
    if categoria not in CONFIG_DOCUMENTOS:
        categoria = "Constancias"
    datos = {
        "NOMBRE_EVENTO": input("Nombre del evento: ").strip(),
        "FECHA_EVENTO": input("Fecha del evento: ").strip(),
        "FECHA_EMISION": input("Fecha de emisión (Enter = hoy): ").strip() or fecha_hoy_es(),
    }
    html_base, _ = cargar_plantilla_default()
    ruta_fondo = ruta_fondo_local()
    fondo = preparar_fondo(Path(ruta_fondo).read_bytes()) if ruta_fondo else None
    zip_bytes, nombre_zip, generadas, errores = generar_zip_constancias(
        analisis["personas"], html_base, datos, categoria,
        plantilla_descripcion=DESCRIPCION_PREDETERMINADA, fondo=fondo,
        on_progress=lambda a, t, m: print(m))
    (BASE_DIR / nombre_zip).write_bytes(zip_bytes)
    print(f"\nListo: {generadas} archivos en '{nombre_zip}'.")
    for e in errores:
        print("Error:", e)


if __name__ == "__main__":
    procesar_por_consola()
