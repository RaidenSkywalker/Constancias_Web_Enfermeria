import hashlib
import json
import os

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import constancias_generar as cg

st.set_page_config(
    page_title="Generador de Constancias - UAS",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ------------------------------------------------------------
# Valores iniciales (solo la primera vez que se abre la página)
# ------------------------------------------------------------
if "categoria_documento" not in st.session_state:
    cat_inicial = cg.CATEGORIAS_DOCUMENTO[0]
    st.session_state["categoria_documento"] = cat_inicial
    st.session_state["titulo_documento"] = cg.CONFIG_DOCUMENTOS[cat_inicial]["titulo"]
if "texto_descripcion" not in st.session_state:
    st.session_state["texto_descripcion"] = cg.DESCRIPCION_PREDETERMINADA
if "fecha_emision" not in st.session_state:
    st.session_state["fecha_emision"] = cg.fecha_hoy_es()


def al_cambiar_categoria():
    cat = st.session_state["categoria_documento"]
    st.session_state["titulo_documento"] = cg.CONFIG_DOCUMENTOS[cat]["titulo"]


# ------------------------------------------------------------
# Utilidades de interfaz
# ------------------------------------------------------------
def boton_ancho(*args, **kwargs):
    """Botón a todo el ancho; funciona en versiones nuevas y viejas de Streamlit."""
    try:
        return st.button(*args, width="stretch", **kwargs)
    except TypeError:
        return st.button(*args, use_container_width=True, **kwargs)


def descarga_ancha(*args, **kwargs):
    try:
        return st.download_button(*args, width="stretch", **kwargs)
    except TypeError:
        return st.download_button(*args, use_container_width=True, **kwargs)


def huella(*partes) -> str:
    """Resumen corto de lo que se usó para generar algo; sirve para saber si ya quedó viejo."""
    h = hashlib.sha256()
    for parte in partes:
        if isinstance(parte, (bytes, bytearray)):
            h.update(hashlib.sha256(parte).digest())
        else:
            h.update(json.dumps(parte, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()


def bloquear_escritura_selectbox(etiquetas):
    """Convierte los selectbox indicados en desplegables sin escritura."""
    etiquetas_js = json.dumps(list(etiquetas), ensure_ascii=False)
    components.html(
        f"""
        <script>
        (function() {{
            const doc = window.parent.document;
            const etiquetas = {etiquetas_js};

            function bloquear() {{
                doc.querySelectorAll('[data-testid="stSelectbox"]').forEach(function(box) {{
                    const texto = box.innerText || "";
                    if (!etiquetas.some(function(e) {{ return texto.includes(e); }})) return;
                    box.querySelectorAll('input').forEach(function(inp) {{
                        inp.setAttribute('readonly', 'true');
                        inp.setAttribute('inputmode', 'none');
                        inp.style.caretColor = 'transparent';
                        inp.style.cursor = 'pointer';
                    }});
                    box.querySelectorAll('[data-baseweb="select"] *').forEach(function(el) {{
                        el.style.cursor = 'pointer';
                    }});
                }});
            }}

            bloquear();
            if (window.parent.__obsSelect) window.parent.__obsSelect.disconnect();
            window.parent.__obsSelect = new MutationObserver(bloquear);
            window.parent.__obsSelect.observe(doc.body, {{ childList: true, subtree: true }});
        }})();
        </script>
        """,
        height=0,
    )


def adaptar_html_para_preview(html_renderizado: str) -> str:
    """Escala la hoja tamaño carta horizontal (11in x 8.5in) para que quepa completa en pantalla."""
    inyeccion = """
    <style>
        html, body {
            width: 100% !important;
            height: auto !important;
            margin: 0 !important;
            padding: 0 !important;
            background: #f1f5f9 !important;
            overflow: hidden !important;
        }
        #preview-stage {
            position: relative !important;
            transform-origin: top left !important;
            box-shadow: 0 10px 25px rgba(15, 23, 42, 0.16);
            margin-top: 12px;
        }
    </style>
    <script>
        (function() {
            const cert = document.querySelector('.cert-container') || document.body.firstElementChild;
            if (!cert) return;
            cert.id = 'preview-stage';

            function ajustarEscala() {
                const anchoDisponible = window.innerWidth - 24;
                const anchoBase = cert.offsetWidth || 1056;
                const altoBase = cert.offsetHeight || 816;
                const escala = Math.min(anchoDisponible / anchoBase, 1);
                const anchoEscalado = anchoBase * escala;
                const margenIzq = Math.max((window.innerWidth - anchoEscalado) / 2, 12);

                cert.style.transform = 'scale(' + escala + ')';
                cert.style.left = margenIzq + 'px';
                document.body.style.height = Math.ceil(altoBase * escala + 28) + 'px';
            }

            window.addEventListener('resize', ajustarEscala);
            window.addEventListener('load', ajustarEscala);
            ajustarEscala();
        })();
    </script>
    """
    if "</body>" in html_renderizado:
        return html_renderizado.replace("</body>", f"{inyeccion}</body>")
    return html_renderizado + inyeccion


# ------------------------------------------------------------
# Lectura con memoria (así la página no repite trabajo pesado en cada clic)
# ------------------------------------------------------------
@st.cache_data(show_spinner=False)
def leer_lista(contenido: bytes, nombre: str):
    encabezados, registros = cg.cargar_registros_desde_bytes(contenido, nombre)
    mapa = cg.mapear_columnas(encabezados)
    return encabezados, registros, mapa, cg.analizar_registros(registros, mapa)


@st.cache_data(show_spinner="Preparando el fondo…")
def fondo_listo(contenido: bytes):
    return cg.preparar_fondo(contenido)


@st.cache_data(show_spinner=False)
def firma_lista(contenido: bytes):
    return cg.preparar_firma(contenido)


@st.cache_data(show_spinner=False)
def leer_archivo_local(ruta: str, modificado: float) -> bytes:
    with open(ruta, "rb") as f:
        return f.read()


def bytes_locales(ruta):
    return leer_archivo_local(ruta, os.path.getmtime(ruta)) if ruta else None


# ============================================================
# PANEL IZQUIERDO: PASO A PASO
# ============================================================
with st.sidebar:
    st.title("Generador de Constancias")
    st.caption("Sigue los pasos de arriba hacia abajo.")

    # ---- Paso 1 ----
    st.markdown("### 1️⃣ ¿Qué documento vas a crear?")
    categoria_documento = st.selectbox(
        "Tipo de documento",
        options=cg.CATEGORIAS_DOCUMENTO,
        key="categoria_documento",
        on_change=al_cambiar_categoria,
        help="Define el nombre de la carpeta y del archivo ZIP (Constancias_… o Reconocimiento_…).",
    )
    bloquear_escritura_selectbox(["Tipo de documento"])

    # ---- Paso 2 ----
    st.markdown("### 2️⃣ Sube tu lista de personas")
    archivo_datos = st.file_uploader(
        "Archivo de Excel o CSV",
        type=["csv", "xlsx", "xls"],
        help="Debe tener las columnas Nombre y Rol. Folio y Correo son opcionales. "
             "El rol de cada persona se toma de este archivo.",
    )
    st.caption("Columnas: **Nombre**, **Rol** (obligatorias) · Folio, Correo (opcionales).")
    descarga_ancha(
        "⬇️ Descargar archivo de ejemplo",
        data=cg.generar_plantilla_excel(),
        file_name="Lista_de_ejemplo.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    encabezados, registros, mapa, analisis, error_datos = [], [], {}, None, None
    if archivo_datos is not None:
        try:
            encabezados, registros, mapa, analisis = leer_lista(archivo_datos.getvalue(), archivo_datos.name)
        except Exception as exc:
            error_datos = str(exc)

    st.divider()

    # ---- Paso 3 ----
    st.markdown("### 3️⃣ Datos del evento")
    nombre_evento = st.text_input(
        "Nombre del evento",
        value=cg.DATOS_EVENTO["NOMBRE_EVENTO"],
        placeholder="Ej. 2do. Coloquio de Investigación del Doctorado...",
    )
    fecha_evento = st.text_input(
        "Fecha del evento",
        value=cg.DATOS_EVENTO["FECHA_EVENTO"],
        placeholder="Ej. 1 de septiembre de 2026",
    )
    fecha_emision = st.text_input(
        "Fecha de emisión (ya viene con la fecha de hoy)",
        key="fecha_emision",
        placeholder="Ej. Culiacán, Sinaloa, martes 1 de septiembre de 2026",
    )
    texto_descripcion = st.text_area(
        "Texto de la constancia",
        key="texto_descripcion",
        height=150,
        help=(
            "Ya viene un texto de ejemplo. Escribe {{Rol}} donde quieras que salga el rol de cada "
            "persona, {{NOMBRE_EVENTO}} para el evento y {{FECHA_EVENTO}} para su fecha. "
            "Usa <strong>texto</strong> para negritas."
        ),
    )

    # ---- Opciones avanzadas ----
    with st.expander("⚙️ Opciones avanzadas (normalmente no se necesitan)"):
        st.markdown("**Fondo y plantilla**")
        archivo_fondo = st.file_uploader(
            "Cambiar la imagen de fondo (JPG o PNG)",
            type=["jpg", "jpeg", "png"],
            help="Si no subes nada, se usa el fondo que viene con el programa.",
        )
        archivo_html = st.file_uploader(
            "Cambiar la plantilla (HTML)", type=["html"],
            help="Si no subes nada, se usa Constancias.html.",
        )

        st.markdown("**Firmas**")
        agregar_firmas = st.checkbox(
            "Agregar las firmas sobre el fondo",
            value=False,
            help="Actívalo solo si tu fondo NO trae las firmas ya impresas.",
        )
        firma_izq_subida = firma_der_subida = None
        ajuste_subir, ajuste_escala = 0.0, 100
        if agregar_firmas:
            firma_izq_subida = st.file_uploader(
                "Firma izquierda (opcional: reemplaza la que ya viene)", type=["png", "jpg", "jpeg"],
                key="firma_izq_subida")
            firma_der_subida = st.file_uploader(
                "Firma derecha (opcional: reemplaza la que ya viene)", type=["png", "jpg", "jpeg"],
                key="firma_der_subida")
            ajuste_subir = st.slider("Subir o bajar las firmas", -5.0, 5.0, 0.0, 0.5,
                                     help="Positivo = más arriba. Se ve al instante en la vista previa.")
            ajuste_escala = st.slider("Tamaño de las firmas (%)", 50, 150, 100, 5)

        st.markdown("**Título sobre el fondo**")
        mostrar_titulo = st.checkbox(
            "Escribir título sobre la imagen de fondo",
            value=False,
            help="Actívalo solo si tu fondo NO trae impresa la palabra CONSTANCIA o RECONOCIMIENTO.",
        )
        titulo_documento = st.text_input("Título del documento", key="titulo_documento",
                                         disabled=not mostrar_titulo)

    nombre_zip_preview = f"{cg.construir_nombre_salida(categoria_documento, nombre_evento)}.zip"
    st.caption(f"**Archivo de salida:** `{nombre_zip_preview}`")


# ============================================================
# PREPARACIÓN DE PLANTILLA, FONDO Y FIRMAS
# ============================================================
avisos_configuracion = []

if archivo_html is not None:
    html_plantilla = archivo_html.getvalue().decode("utf-8", errors="replace")
    origen_html = f"Cargada: {archivo_html.name}"
else:
    try:
        html_plantilla, ruta_html = cg.cargar_plantilla_default()
        origen_html = f"Local: {os.path.basename(ruta_html)}"
    except FileNotFoundError:
        st.error("No se encontró la plantilla Constancias.html junto al programa. "
                 "Ábrela en «Opciones avanzadas» y súbela.")
        st.stop()

fondo, origen_fondo = None, "Sin imagen de fondo"
try:
    if archivo_fondo is not None:
        fondo = fondo_listo(archivo_fondo.getvalue())
        origen_fondo = f"Cargada: {archivo_fondo.name}"
    else:
        ruta_fondo = cg.ruta_fondo_local()
        if ruta_fondo:
            fondo = fondo_listo(bytes_locales(ruta_fondo))
            origen_fondo = f"Local: {os.path.basename(ruta_fondo)}"
        else:
            avisos_configuracion.append(
                f"No encontré el fondo «{cg.ARCHIVO_FONDO_PREFERIDO}». Los documentos saldrán sin fondo "
                "a menos que subas una imagen en «Opciones avanzadas».")
except Exception as exc:
    avisos_configuracion.append(f"No pude leer la imagen de fondo ({exc}). Prueba con otro JPG o PNG.")

firmas = None
if agregar_firmas:
    try:
        origen_izq = firma_izq_subida.getvalue() if firma_izq_subida else bytes_locales(cg.ruta_firma_local("izq"))
        origen_der = firma_der_subida.getvalue() if firma_der_subida else bytes_locales(cg.ruta_firma_local("der"))
        if not origen_izq and not origen_der:
            avisos_configuracion.append("Activaste las firmas, pero no encontré ningún archivo de firma.")
        else:
            firmas = {
                "izq": firma_lista(origen_izq) if origen_izq else None,
                "der": firma_lista(origen_der) if origen_der else None,
                "subir": ajuste_subir,
                "escala": ajuste_escala,
            }
        if not cg.plantilla_tiene(html_plantilla, "FIRMAS"):
            avisos_configuracion.append(
                "Tu plantilla HTML no tiene el lugar para las firmas ({{FIRMAS}}), por eso no aparecerán.")
    except Exception as exc:
        avisos_configuracion.append(f"No pude leer una de las firmas ({exc}). Prueba con un PNG o JPG válido.")

if mostrar_titulo and not cg.plantilla_tiene(html_plantilla, "TITULO_DOCUMENTO"):
    avisos_configuracion.append(
        "Tu plantilla HTML no tiene el lugar para el título ({{TITULO_DOCUMENTO}}), por eso no aparecerá.")

if not cg.qr_disponible():
    avisos_configuracion.append(
        "Falta la librería «segno», así que los documentos saldrán SIN código QR. "
        "Agrega «segno» a requirements.txt.")

# ============================================================
# ÁREA PRINCIPAL
# ============================================================
st.subheader("Vista previa del documento")

col_info1, col_info2, col_info3 = st.columns(3)
col_info1.caption(f"**Plantilla:** {origen_html}")
col_info2.caption(f"**Fondo:** {origen_fondo}")
col_info3.caption(f"**Personas válidas:** {len(analisis['personas']) if analisis else 0}")

for aviso in avisos_configuracion:
    st.warning(aviso)

# ---- Revisión del archivo ----
if error_datos:
    st.error(f"No pude leer tu archivo. {error_datos}")
elif analisis:
    for mensaje in analisis["bloqueantes"]:
        st.error(mensaje)
    for mensaje in analisis["avisos"]:
        st.warning(mensaje)
    for mensaje in analisis["info"]:
        st.info(mensaje)
    if analisis["personas"] and not analisis["bloqueantes"]:
        roles_txt = " · ".join(f"{rol}: {n}" for rol, n in analisis["roles"].items())
        st.success(f"Archivo revisado: {len(analisis['personas'])} personas listas. Roles → {roles_txt}")
        st.caption("Revisa que los roles estén bien escritos (por ejemplo, «Ponete» en vez de «Ponente» "
                   "se vería como un rol distinto en la lista de arriba).")

personas = analisis["personas"] if (analisis and not analisis["bloqueantes"]) else []

# ---- Persona de la vista previa ----
if personas:
    opciones_preview = [f"{i + 1}. {p['nombre']} — {p['rol']} ({p['folio']})" for i, p in enumerate(personas)]
    indice_preview = st.selectbox(
        "Elige una persona para ver cómo queda su documento",
        options=range(len(opciones_preview)),
        format_func=lambda i: opciones_preview[i],
    )
    persona_preview = personas[indice_preview]
else:
    st.info("Sube tu lista en el paso 2 y completa los datos del evento. Mientras tanto verás un ejemplo.")
    indice_preview = None
    persona_preview = {"fila": 0, "nombre": "María Guadalupe Pérez López", "rol": "Ponente",
                       "folio": f"{cg.PREFIJO_FOLIO}-001"}

datos_evento = {
    "NOMBRE_EVENTO": nombre_evento.strip(),
    "FECHA_EVENTO": fecha_evento.strip(),
    "FECHA_EMISION": fecha_emision.strip(),
}
# En la vista previa los datos vacíos se muestran como recordatorio
datos_preview = {
    "NOMBRE_EVENTO": datos_evento["NOMBRE_EVENTO"] or "[Nombre del evento]",
    "FECHA_EVENTO": datos_evento["FECHA_EVENTO"] or "[Fecha del evento]",
    "FECHA_EMISION": datos_evento["FECHA_EMISION"] or "[Fecha de emisión]",
}

descripcion_preview = texto_descripcion.strip() or "[Escribe el texto de la constancia en el paso 3]"
html_renderizado = cg.renderizar_html(
    html_plantilla=html_plantilla,
    folio=persona_preview["folio"],
    nombre=persona_preview["nombre"],
    rol=persona_preview["rol"],
    datos_evento=datos_preview,
    categoria_documento=categoria_documento,
    mostrar_titulo=mostrar_titulo,
    titulo_personalizado=titulo_documento,
    plantilla_descripcion=descripcion_preview,
    fondo=fondo,
    firmas=firmas,
)
components.html(adaptar_html_para_preview(html_renderizado), height=640, scrolling=False)

# ---- Avisos sobre el texto ----
desconocidas = cg.variables_desconocidas(texto_descripcion)
if desconocidas:
    st.error(
        "En el texto de la constancia hay palabras entre llaves que no existen: "
        + ", ".join(f"`{d}`" for d in desconocidas)
        + ". Las que sí existen son: "
        + ", ".join(f"`{{{{{v}}}}}`" for v in cg.VARIABLES_DESCRIPCION) + "."
    )
usadas = cg.variables_usadas(texto_descripcion)
if texto_descripcion.strip() and "rol" not in usadas and "tipoconstancia" not in usadas:
    st.info("Tu texto no incluye {{Rol}}, así que el rol del archivo no aparecerá en el documento "
            "(a menos que tu plantilla lo muestre).")
valores_preview = cg._valores_persona(persona_preview["nombre"], persona_preview["rol"],
                                      persona_preview["folio"], datos_preview)
if len(cg.texto_plano_descripcion(descripcion_preview, valores_preview)) > cg.LARGO_DESCRIPCION_AVISO:
    st.warning("El texto de la constancia es largo y podría encimarse con la fecha. "
               "Revisa la vista previa o acórtalo.")

# ============================================================
# ¿YA SE PUEDE CREAR TODO?
# ============================================================
pendientes = []
if archivo_datos is None:
    pendientes.append("subir tu lista de personas (paso 2)")
elif error_datos or not analisis or analisis["bloqueantes"] or not personas:
    pendientes.append("corregir tu archivo (mira el aviso en rojo)")
if not nombre_evento.strip():
    pendientes.append("escribir el nombre del evento")
if not fecha_emision.strip():
    pendientes.append("escribir la fecha de emisión")
if not texto_descripcion.strip():
    pendientes.append("escribir el texto de la constancia")
if "fechaevento" in usadas and not fecha_evento.strip():
    pendientes.append("escribir la fecha del evento")
if desconocidas:
    pendientes.append("corregir las palabras entre llaves del texto")
error_pdf = cg.pdf_disponible()
if error_pdf:
    pendientes.append("arreglar el motor de PDF (mira el aviso en rojo)")
listo = not pendientes

if error_pdf:
    st.error(error_pdf)

huella_lote = huella(
    categoria_documento, mostrar_titulo, titulo_documento, texto_descripcion, datos_evento,
    archivo_datos.getvalue() if archivo_datos is not None else b"",
    html_plantilla, fondo[0] if fondo else b"",
    (firmas["izq"] or b"") if firmas else b"", (firmas["der"] or b"") if firmas else b"",
    (firmas["subir"], firmas["escala"]) if firmas else None,
)

# ============================================================
# BOTONES (panel izquierdo, al final) Y RESULTADOS
# ============================================================
with st.sidebar:
    st.divider()
    st.markdown("### 4️⃣ Crea los documentos")
    boton_generar = boton_ancho("Crear todos los documentos (ZIP)", type="primary", disabled=not listo)
    if pendientes:
        st.info("Para poder crearlos falta:\n" + "\n".join(f"- {p}" for p in pendientes))

st.divider()
st.markdown("#### Descargar solo el documento de esta persona")
if personas:
    col_btn1, col_btn2 = st.columns([1, 2])
    with col_btn1:
        crear_individual = boton_ancho("1️⃣ Crear su PDF", disabled=not listo, key="crear_individual")
    huella_ind = huella(huella_lote, indice_preview)
    if crear_individual:
        with st.spinner("Creando PDF…"):
            try:
                html_individual = cg.renderizar_html(
                    html_plantilla=html_plantilla,
                    folio=persona_preview["folio"],
                    nombre=persona_preview["nombre"],
                    rol=persona_preview["rol"],
                    datos_evento=datos_evento,
                    categoria_documento=categoria_documento,
                    mostrar_titulo=mostrar_titulo,
                    titulo_personalizado=titulo_documento,
                    plantilla_descripcion=texto_descripcion.strip(),
                    fondo=fondo,
                    firmas=firmas,
                )
                pdf_individual = cg.generar_pdf_bytes(html_individual)
                nombre_pdf = (f"{cg.sanitizar_nombre(persona_preview['folio'], 'Folio', 40, permitir='-')}_"
                              f"{cg.sanitizar_nombre(persona_preview['nombre'], 'Participante')}.pdf")
                st.session_state["pdf_individual"] = (nombre_pdf, pdf_individual, huella_ind)
            except Exception as exc:
                st.session_state.pop("pdf_individual", None)
                st.error(f"No se pudo crear el PDF: {exc}")
    guardado = st.session_state.get("pdf_individual")
    if guardado and guardado[2] == huella_ind:
        col_btn2.download_button(
            label=f"2️⃣ Descargar {guardado[0]}",
            data=guardado[1],
            file_name=guardado[0],
            mime="application/pdf",
        )
    elif guardado:
        st.caption("Cambiaste algo (persona, texto, fondo…). Vuelve a crear el PDF para actualizarlo.")
else:
    st.caption("Aparece cuando subas una lista válida.")

# ---- Lote ZIP ----
if boton_generar and listo:
    barra = st.progress(0, text="Preparando…")

    def actualizar_progreso(actual: int, total: int, mensaje: str):
        barra.progress(actual / max(total, 1), text=mensaje)

    zip_bytes, nombre_zip, generadas, errores = cg.generar_zip_constancias(
        personas=personas,
        html_plantilla=html_plantilla,
        datos_evento=datos_evento,
        categoria_documento=categoria_documento,
        mostrar_titulo=mostrar_titulo,
        titulo_personalizado=titulo_documento,
        plantilla_descripcion=texto_descripcion.strip(),
        fondo=fondo,
        firmas=firmas,
        on_progress=actualizar_progreso,
    )
    barra.empty()
    st.session_state["resultado_lote"] = {
        "zip_bytes": zip_bytes, "nombre_zip": nombre_zip, "generadas": generadas,
        "errores": errores, "huella": huella_lote, "total": len(personas),
    }

st.divider()
res = st.session_state.get("resultado_lote")
if res:
    if res["huella"] == huella_lote:
        if res["generadas"]:
            st.success(f"Listo: se crearon {res['generadas']} de {res['total']} documentos en «{res['nombre_zip']}».")
        if res["errores"]:
            st.error(f"{len(res['errores'])} documento(s) no se pudieron crear.")
            with st.expander("Ver detalles de los errores"):
                for err in res["errores"]:
                    st.write(f"- {err}")
        if res["generadas"]:
            descarga_ancha(
                label=f"⬇️ Descargar {res['nombre_zip']}",
                data=res["zip_bytes"],
                file_name=res["nombre_zip"],
                mime="application/zip",
                type="primary",
            )
    else:
        st.info("Cambiaste algo después de crear el ZIP (lista, texto, fondo, firmas…). "
                "Presiona de nuevo «Crear todos los documentos» para actualizarlo.")

if registros:
    with st.expander("Ver la tabla de tu archivo y cómo se leyó"):
        st.write("**Columnas detectadas:**", mapa)
        st.dataframe(pd.DataFrame(registros))
