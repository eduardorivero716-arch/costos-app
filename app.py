"""Calculadora de Costos y Precios Rentables — interfaz Streamlit + Supabase.

Ejecutar:  streamlit run app.py
Las fórmulas viven en core.py; los datos viven en Supabase (db.py). Aquí solo hay pantallas.
"""
import time
from dataclasses import asdict
import pandas as pd
import streamlit as st
from postgrest.exceptions import APIError
import core, db

st.set_page_config(page_title="Costos y Precios Rentables", page_icon="💲", layout="wide")

VERDE, NARANJA, ROJO = "#1B4332", "#F28C28", "#C62828"
COLOR_ESTADO = {"Rentable": "#D8F3DC", "Revisar precio": "#FFE8CC", "Margen insuficiente": "#F28C28",
                "Pérdida": "#C62828", "Datos incompletos": "#E7E9EB", "Error en parámetros": "#7F1D1D"}

# ---------- conexión (cliente cacheado con st.cache_resource dentro de db.connect) ----------
try:
    con = db.connect()
except Exception as e:
    st.error("No se pudo crear el cliente de Supabase. Revise los Secrets: sección [supabase] con 'url' y 'key'.")
    st.caption(f"Detalle: {e}")
    st.stop()


# ---------- utilidades ----------
def clp(x, dec=0):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "-"
    s = f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"${s}"

def pct(x, dec=1):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "-"
    return f"{x*100:.{dec}f}%".replace(".", ",")

def calcular():
    p = db.get_params(con)
    res = core.calcular_todo(db.listar_productos(con), db.todas_lineas(con), db.insumos_dict(con), db.total_fijos(con), p)
    return p, res

def df_resultados(res):
    return pd.DataFrame([{
        "Código": r.codigo, "Producto": r.nombre, "Costo ingredientes": r.costo_ingredientes, "Costo envases": r.costo_envases,
        "Otros variables": r.otros_variables, "Costos fijos asignados": r.costos_fijos, "Costo total relevante": r.costo_relevante,
        "% Impuestos": r.pct_impuestos, "% Com. tarjeta": r.pct_tarjeta, "% Com. delivery": r.pct_delivery,
        "Markup deseado": r.markup_deseado, "Precio sugerido": r.precio_sugerido if r.precio_sugerido is not None else (r.mensaje_precio or "-"),
        "Precio actual": r.precio_actual, "Markup real": r.markup_real, "Ganancia por unidad": r.ganancia_unidad,
        "Margen de contribución": r.margen_contribucion, "% Costo alimentos (CMV)": r.cmv, "Estado": r.estado,
    } for r in res])

def estilo_estado(v):
    bg = COLOR_ESTADO.get(v)
    if not bg:
        return ""
    fg = "#1B4332" if v in ("Rentable", "Revisar precio", "Datos incompletos") else "#FFFFFF"
    return f"background-color:{bg};color:{fg};font-weight:bold"

def tabla_formateada(df):
    money = ["Costo ingredientes", "Costo envases", "Otros variables", "Costos fijos asignados", "Costo total relevante",
             "Precio sugerido", "Precio actual", "Ganancia por unidad"]
    pcts = ["% Impuestos", "% Com. tarjeta", "% Com. delivery", "Markup deseado", "Markup real", "Margen de contribución", "% Costo alimentos (CMV)"]
    fm = {c: (lambda v: clp(v) if not isinstance(v, str) else v) for c in money if c in df}
    fm.update({c: pct for c in pcts if c in df})
    return df.style.format(fm, na_rep="-").map(estilo_estado, subset=["Estado"])

def aviso_error(e):
    """Traduce errores de Postgres/Supabase a mensajes claros."""
    msg = str(e)
    code = getattr(e, "code", None)
    if isinstance(e, APIError):
        if code == "23505" or "duplicate key" in msg:
            st.error("Ese código ya existe. Use un código único.")
        elif code == "23503" or "foreign key" in msg.lower():
            st.error("No se puede borrar: está siendo usado en una receta (o el código referenciado no existe).")
        elif code == "23514" or "check constraint" in msg.lower():
            st.error("Dato inválido: revise que cantidades y rendimientos sean mayores que cero y los montos no sean negativos.")
        else:
            st.error(f"Error de base de datos: {msg}")
    else:
        st.error(f"Error: {e}")

def ejecutar(fn, *args, **kwargs):
    """Ejecuta una escritura en Supabase; devuelve True si salió bien."""
    try:
        fn(*args, **kwargs)
        return True
    except Exception as e:
        aviso_error(e)
        return False


# ---------- login (todo lo que sigue exige sesión iniciada) ----------
MAX_INTENTOS, BLOQUEO_SEG = 5, 60


def pantalla_login():
    _, centro, _ = st.columns([1, 1.2, 1])
    with centro:
        st.markdown("## 💲 Costos y Precios Rentables")
        st.caption("Inicie sesión para continuar.")
        restante = st.session_state.get("bloqueo_hasta", 0) - time.time()
        if restante > 0:
            st.error(f"Demasiados intentos fallidos. Espere {int(restante) + 1} segundos.")
            return
        with st.form("login"):
            usuario_in = st.text_input("Usuario")
            clave_in = st.text_input("Contraseña", type="password")
            if st.form_submit_button("Ingresar", use_container_width=True):
                try:
                    u = db.autenticar(con, usuario_in, clave_in)
                except Exception as e:
                    st.error("No se pudo verificar el acceso. ¿Ejecutó schema_usuarios.sql en Supabase?")
                    st.caption(f"Detalle: {e}")
                    return
                if u:
                    st.session_state["usuario"] = u
                    st.session_state["intentos"] = 0
                    st.rerun()
                else:
                    st.session_state["intentos"] = st.session_state.get("intentos", 0) + 1
                    if st.session_state["intentos"] >= MAX_INTENTOS:
                        st.session_state["bloqueo_hasta"] = time.time() + BLOQUEO_SEG
                        st.session_state["intentos"] = 0
                        st.rerun()
                    st.error("Usuario o contraseña incorrectos.")


def form_cambiar_password(usuario, forzado=False):
    with st.form("cambiar_password", clear_on_submit=True):
        actual = st.text_input("Contraseña actual", type="password")
        nueva = st.text_input(f"Nueva contraseña (mínimo {db.MIN_PASSWORD} caracteres)", type="password")
        repetir = st.text_input("Repita la nueva contraseña", type="password")
        if st.form_submit_button("Cambiar contraseña"):
            if nueva != repetir:
                st.error("Las contraseñas nuevas no coinciden.")
            else:
                try:
                    db.cambiar_password(con, usuario["username"], actual, nueva)
                except ValueError as e:
                    st.error(str(e))
                except Exception as e:
                    aviso_error(e)
                else:
                    st.session_state["usuario"]["debe_cambiar"] = False
                    if forzado:
                        st.rerun()
                    st.success("Contraseña actualizada en Supabase.")


if "usuario" not in st.session_state:
    pantalla_login()
    st.stop()

usuario = st.session_state["usuario"]

if usuario.get("debe_cambiar"):
    _, centro, _ = st.columns([1, 1.2, 1])
    with centro:
        st.markdown("## 🔒 Cambie su contraseña")
        st.warning("Está usando una contraseña inicial. Defina una nueva para continuar.")
        form_cambiar_password(usuario, forzado=True)
        if st.button("Cerrar sesión"):
            st.session_state.clear()
            st.rerun()
    st.stop()


# ---------- navegación ----------
st.sidebar.title("💲 Precios Rentables")
st.sidebar.caption(f"👤 {usuario['nombre']} · {usuario['rol']}")
pagina = st.sidebar.radio("Ir a", ["📊 Dashboard", "📋 Productos y recetas", "🥕 Insumos", "⚙️ Parámetros", "💲 Precios rentables", "🔒 Seguridad"])
if st.sidebar.button("🔄 Recargar datos"):
    st.cache_data.clear()
    st.rerun()
if st.sidebar.button("🚪 Cerrar sesión"):
    st.session_state.clear()
    st.rerun()

try:
    params, resultados = calcular()
except Exception as e:
    st.error("No se pudieron leer los datos de Supabase. Verifique que ejecutó el script SQL y que la clave en Secrets es correcta.")
    st.caption(f"Detalle: {e}")
    st.stop()

if params.denominador <= 0:
    st.error("⚠️ Los % sobre la venta (impuestos + comisiones efectivas) suman 100% o más. "
             "No se pueden calcular precios sugeridos. Corrija en ⚙️ Parámetros.")


# =====================================================================
if pagina == "📊 Dashboard":
    st.title("Dashboard gerencial")
    if not resultados:
        st.info("Aún no hay productos. Cree el primero en 📋 Productos y recetas.")
    else:
        df = df_resultados(resultados)
        completos = df[df["Estado"].isin(["Rentable", "Revisar precio", "Margen insuficiente", "Pérdida"])]
        c = st.columns(5)
        c[0].metric("Productos registrados", len(df))
        c[1].metric("Con datos completos", len(completos))
        c[2].metric("Con pérdidas", int((df["Estado"] == "Pérdida").sum()))
        c[3].metric("CMV sobre el objetivo", int((completos["% Costo alimentos (CMV)"] > params.cmv_obj).sum()))
        c[4].metric("Costos fijos mensuales", clp(db.total_fijos(con)))
        c = st.columns(5)
        prom = lambda col: completos[col].mean() if len(completos) else None
        c[0].metric("CMV promedio", pct(prom("% Costo alimentos (CMV)")) if len(completos) else "Sin datos", f"objetivo {pct(params.cmv_obj)}", delta_color="off")
        c[1].metric("Markup real promedio", pct(prom("Markup real")) if len(completos) else "Sin datos", f"deseado {pct(params.markup)}", delta_color="off")
        c[2].metric("Ganancia prom. / unidad", clp(prom("Ganancia por unidad")) if len(completos) else "Sin datos")
        c[3].metric("Margen contrib. promedio", pct(prom("Margen de contribución")) if len(completos) else "Sin datos", f"objetivo {pct(params.cm_obj)}", delta_color="off")
        unidades = sum(p["unidades_mes"] for p in db.listar_productos(con))
        c[4].metric("Costo fijo asignado / unidad", clp(resultados[0].costos_fijos, 0))
        if params.metodo_fijos == "Por unidades vendidas" and unidades <= 0:
            st.warning("Registre las unidades vendidas por producto: sin ellas los costos fijos asignados quedan en 0.")
        izq, der = st.columns([1, 2])
        with izq:
            st.subheader("Productos por estado")
            conteo = df["Estado"].value_counts().reindex(core.ESTADOS, fill_value=0)
            st.dataframe(conteo.rename("Productos"), use_container_width=True)
        with der:
            st.subheader("Precio actual vs. sugerido")
            g = df[["Producto", "Precio actual", "Precio sugerido"]].copy()
            g["Precio sugerido"] = pd.to_numeric(g["Precio sugerido"], errors="coerce")
            st.bar_chart(g.set_index("Producto"))
        st.subheader("Resumen por producto")
        cols = ["Código", "Producto", "Costo ingredientes", "Precio actual", "Precio sugerido", "Ganancia por unidad",
                "% Costo alimentos (CMV)", "Markup real", "Margen de contribución", "Estado"]
        st.dataframe(tabla_formateada(df[cols]), use_container_width=True, hide_index=True)


# =====================================================================
elif pagina == "🥕 Insumos":
    st.title("Insumos")
    ins = db.listar_insumos(con)
    if ins:
        tabla = pd.DataFrame(ins)
        tabla["Costo por unidad base"] = [core.costo_unidad_base(r["precio_total"], r["cantidad"], r["unidad_compra"]) for r in ins]
        tabla["Unidad base"] = [core.unidad_base(r["unidad_compra"]) for r in ins]
        tabla = tabla.rename(columns={"codigo": "Código", "nombre": "Ingrediente", "categoria": "Categoría", "proveedor": "Proveedor",
                                      "unidad_compra": "Unidad de compra", "cantidad": "Cantidad comprada", "precio_total": "Precio total",
                                      "fecha": "Actualizado", "obs": "Observaciones"})
        tabla = tabla[["Código", "Ingrediente", "Categoría", "Proveedor", "Unidad de compra", "Cantidad comprada", "Unidad base",
                       "Precio total", "Costo por unidad base", "Actualizado", "Observaciones"]]
        st.dataframe(tabla.style.format({"Precio total": lambda v: clp(v), "Costo por unidad base": lambda v: clp(v, 2)}),
                     use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay insumos. Agregue el primero en la pestaña ➕ Agregar insumo.")
    categorias = db.listar_categorias(con)
    t1, t2 = st.tabs(["➕ Agregar insumo", "✏️ Editar / eliminar"])
    with t1:
        with st.form("nuevo_insumo", clear_on_submit=True):
            a, b = st.columns(2)
            codigo = a.text_input("Código (único)"); nombre = b.text_input("Nombre del ingrediente")
            categoria = a.selectbox("Categoría", categorias); proveedor = b.text_input("Proveedor")
            unidad = a.selectbox("Unidad de compra", list(core.UNIDADES)); cantidad = b.number_input("Cantidad comprada", min_value=0.0, value=1.0, step=0.1)
            precio = a.number_input("Precio total de compra (CLP)", min_value=0.0, step=100.0); obs = b.text_input("Observaciones")
            if st.form_submit_button("Guardar insumo"):
                if not codigo.strip() or not nombre.strip() or cantidad <= 0:
                    st.error("Complete código, nombre y una cantidad mayor que cero.")
                elif ejecutar(db.guardar_insumo, con, dict(codigo=codigo.strip(), nombre=nombre.strip(), categoria=categoria, proveedor=proveedor,
                                                           unidad_compra=unidad, cantidad=cantidad, precio_total=precio, obs=obs)):
                    st.rerun()
    with t2:
        if ins:
            insd = db.insumos_dict(con)
            sel = st.selectbox("Insumo", list(insd), format_func=lambda c: f"{c} — {insd[c]['nombre']}")
            cur = insd[sel]
            with st.form(f"edit_{sel}"):
                a, b = st.columns(2)
                nombre = a.text_input("Nombre", cur["nombre"]); proveedor = b.text_input("Proveedor", cur["proveedor"] or "")
                cat_i = categorias.index(cur["categoria"]) if cur["categoria"] in categorias else 0
                categoria = a.selectbox("Categoría", categorias, index=cat_i)
                unidad = b.selectbox("Unidad de compra", list(core.UNIDADES), index=list(core.UNIDADES).index(cur["unidad_compra"]))
                cantidad = a.number_input("Cantidad comprada", min_value=0.0, value=float(cur["cantidad"]), step=0.1)
                precio = b.number_input("Precio total (CLP)", min_value=0.0, value=float(cur["precio_total"]), step=100.0)
                obs = a.text_input("Observaciones", cur["obs"] or "")
                if st.form_submit_button("Guardar cambios"):
                    if not nombre.strip() or cantidad <= 0:
                        st.error("Complete el nombre y una cantidad mayor que cero.")
                    elif ejecutar(db.guardar_insumo, con, dict(codigo=sel, nombre=nombre.strip(), categoria=categoria, proveedor=proveedor,
                                                               unidad_compra=unidad, cantidad=cantidad, precio_total=precio, obs=obs), nuevo=False):
                        st.rerun()
            if st.button(f"🗑️ Eliminar {sel}"):
                if ejecutar(db.eliminar_insumo, con, sel):
                    st.rerun()
        else:
            st.info("No hay insumos para editar.")


# =====================================================================
elif pagina == "📋 Productos y recetas":
    st.title("Productos y recetas")
    prods = db.listar_productos(con)
    nombre_prod = {p["codigo"]: p["nombre"] for p in prods}
    t_rec, t_prod = st.tabs(["🍳 Receta (ficha técnica)", "📦 Datos del producto"])

    with t_prod:
        st.caption("Rendimiento = cuántas unidades/porciones salen de la receta (el costo por unidad = costo de la receta ÷ rendimiento).")
        modo = st.radio("Acción", ["Nuevo producto", "Editar / eliminar"], horizontal=True)
        cur = {}
        mostrar_form = True
        if modo == "Editar / eliminar":
            if not prods:
                st.info("No hay productos.")
                mostrar_form = False
            else:
                sel = st.selectbox("Producto", list(nombre_prod), format_func=lambda c: f"{c} — {nombre_prod[c]}")
                cur = next(p for p in prods if p["codigo"] == sel)
        if mostrar_form:
            with st.form("form_producto", clear_on_submit=(modo == "Nuevo producto")):
                a, b = st.columns(2)
                codigo = a.text_input("Código (único)", cur.get("codigo", ""), disabled=bool(cur)); nombre = b.text_input("Nombre", cur.get("nombre", ""))
                rend = a.number_input("Rendimiento de la receta (unidades)", min_value=0.01, value=float(cur.get("rendimiento", 1.0)), step=1.0)
                envase = b.number_input("Costo de envases por unidad (CLP)", min_value=0.0, value=float(cur.get("envase", 0.0)), step=10.0)
                otros = a.number_input("Otros costos variables por unidad (CLP)", min_value=0.0, value=float(cur.get("otros_var", 0.0)), step=10.0)
                unid = b.number_input("Unidades vendidas por mes", min_value=0.0, value=float(cur.get("unidades_mes", 0.0)), step=10.0)
                precio = a.number_input("Precio de venta actual (CLP)", min_value=0.0, value=float(cur.get("precio_actual", 0.0)), step=100.0)
                obs = b.text_input("Observaciones", cur.get("obs", "") or "")
                if st.form_submit_button("Guardar producto"):
                    if not (codigo.strip() or cur) or not nombre.strip():
                        st.error("Complete código y nombre.")
                    elif ejecutar(db.guardar_producto, con, dict(codigo=cur.get("codigo") or codigo.strip(), nombre=nombre.strip(), rendimiento=rend,
                                                                 envase=envase, otros_var=otros, unidades_mes=unid, precio_actual=precio, obs=obs),
                                  nuevo=not cur):
                        st.rerun()
            if cur and st.button(f"🗑️ Eliminar {cur['codigo']} y su receta"):
                if ejecutar(db.eliminar_producto, con, cur["codigo"]):
                    st.rerun()

    with t_rec:
        if not prods:
            st.info("Primero cree un producto en la pestaña 'Datos del producto'.")
        else:
            cod = st.selectbox("Producto", list(nombre_prod), format_func=lambda c: f"{c} — {nombre_prod[c]}", key="prod_receta")
            insd = db.insumos_dict(con)
            lineas = db.lineas_producto(con, cod)
            filas = []
            for ln in lineas:
                q_base, costo, est = core.linea_receta(ln["cantidad"], ln["unidad"], insd.get(ln["insumo"]))
                i = insd.get(ln["insumo"])
                filas.append({"ID": ln["id"], "Insumo": ln["insumo"], "Ingrediente": i["nombre"] if i else "⚠ no encontrado",
                              "Cantidad": ln["cantidad"], "Unidad": ln["unidad"], "Cantidad en unidad base": q_base,
                              "Costo de la línea": costo, "Estado": est})
            if filas:
                dfl = pd.DataFrame(filas)
                st.dataframe(dfl.style.format({"Costo de la línea": lambda v: clp(v, 2), "Cantidad en unidad base": lambda v: "-" if v is None or pd.isna(v) else f"{v:,.2f}"}, na_rep="-"),
                             use_container_width=True, hide_index=True)
            else:
                st.info("Esta receta aún no tiene ingredientes.")
            r = next(x for x in resultados if x.codigo == cod)
            m = st.columns(5)
            m[0].metric("Costo ingredientes (por unidad)", clp(r.costo_ingredientes, 0))
            m[1].metric("Costo total relevante", clp(r.costo_relevante, 0))
            m[2].metric("Precio sugerido", clp(r.precio_sugerido) if r.precio_sugerido is not None else (r.mensaje_precio or "-"))
            m[3].metric("Ganancia por unidad", clp(r.ganancia_unidad))
            m[4].metric("Estado", r.estado)

            st.subheader("Agregar ingrediente")
            if not insd:
                st.warning("No hay insumos registrados. Cree uno en 🥕 Insumos.")
            else:
                # fuera del form para que la lista de unidades se actualice al cambiar el insumo
                ic = st.selectbox("Insumo", list(insd), format_func=lambda c: f"{c} — {insd[c]['nombre']}", key="ins_linea")
                base = core.unidad_base(insd[ic]["unidad_compra"])
                unidades_ok = core.unidades_compatibles(base)
                a, b, c3 = st.columns(3)
                cant = a.number_input("Cantidad utilizada", min_value=0.0, value=0.0, step=1.0, key="cant_linea")
                uni = b.selectbox(f"Unidad (compatibles con {base})", unidades_ok, key="uni_linea")
                if c3.button("➕ Agregar a la receta"):
                    if cant <= 0:
                        st.error("La cantidad debe ser mayor que cero.")
                    elif ejecutar(db.agregar_linea, con, cod, ic, cant, uni):
                        st.rerun()
            if lineas:
                del_id = st.selectbox("Quitar línea", [l["id"] for l in lineas], format_func=lambda i: next(f"{l['insumo']} — {l['cantidad']} {l['unidad']}" for l in lineas if l["id"] == i))
                if st.button("🗑️ Quitar de la receta"):
                    if ejecutar(db.eliminar_linea, con, del_id):
                        st.rerun()


# =====================================================================
elif pagina == "⚙️ Parámetros":
    st.title("Costos y comisiones")
    st.caption("Defina las tasas que correspondan a su negocio. Se guardan en Supabase y se aplican a todos los cálculos.")
    with st.form("params"):
        st.subheader("Cargos sobre la venta y objetivos")
        a, b, c = st.columns(3)
        imp = a.number_input("Impuestos aplicables (% del precio)", 0.0, 100.0, params.impuestos * 100, 0.1)
        ct = b.number_input("Comisión por tarjeta (%)", 0.0, 100.0, params.com_tarjeta * 100, 0.1)
        mt = c.number_input("% de ventas pagadas con tarjeta", 0.0, 100.0, params.mix_tarjeta * 100, 1.0)
        cd = a.number_input("Comisión de delivery (%)", 0.0, 100.0, params.com_delivery * 100, 0.1)
        md = b.number_input("% de ventas por delivery", 0.0, 100.0, params.mix_delivery * 100, 1.0)
        mk = c.number_input("Markup deseado (%)", 0.0, 1000.0, params.markup * 100, 1.0)
        cmv = a.number_input("CMV objetivo (% costo de alimentos)", 0.0, 100.0, params.cmv_obj * 100, 1.0)
        cmo = b.number_input("Margen de contribución objetivo (%)", 0.0, 100.0, params.cm_obj * 100, 1.0)
        st.subheader("Distribución de costos fijos")
        a, b, c = st.columns(3)
        metodo = a.selectbox("Método", core.METODOS_FIJOS, index=core.METODOS_FIJOS.index(params.metodo_fijos))
        manual = b.number_input("Monto fijo por unidad (si aplica, CLP)", 0.0, value=float(params.fijo_manual_unidad), step=10.0)
        fact = c.number_input("Facturación promedio mensual (opcional, CLP)", 0.0, value=float(params.facturacion_mensual), step=10000.0)
        st.subheader("Umbrales de estado")
        a, b, c = st.columns(3)
        tc = a.number_input("Tolerancia sobre CMV objetivo (puntos %)", 0.0, 100.0, params.tol_cmv * 100, 0.5)
        tp = b.number_input("Tolerancia bajo precio sugerido (%)", 0.0, 100.0, params.tol_precio * 100, 0.5)
        gm = c.number_input("Ganancia mínima por unidad (CLP)", value=float(params.ganancia_min), step=10.0)
        if st.form_submit_button("Guardar parámetros"):
            nuevo = core.Params(imp / 100, ct / 100, mt / 100, cd / 100, md / 100, mk / 100, cmv / 100, cmo / 100, metodo, manual, fact, tc / 100, tp / 100, gm)
            if ejecutar(db.save_params, con, nuevo):
                if nuevo.denominador <= 0:
                    st.error("Guardado, pero los % sobre la venta suman 100% o más: no se podrán calcular precios sugeridos.")
                else:
                    st.rerun()
    st.info(f"Comisión de tarjeta efectiva: {pct(params.pct_tarjeta_ef,2)} · Delivery efectiva: {pct(params.pct_delivery_ef,2)} · "
            f"Suma de % sobre la venta: {pct(params.suma_pct,2)} · Denominador (1 − suma): {params.denominador:.4f}")

    st.subheader("Costos fijos mensuales")
    st.caption("No incluya aquí comisiones de tarjeta/delivery ni impuestos sobre ventas: ya están como %.")
    fijos = db.listar_fijos(con)
    if fijos:
        st.dataframe(pd.DataFrame(fijos).rename(columns={"id": "ID", "descripcion": "Descripción", "valor": "Valor mensual", "categoria": "Categoría"})
                     .style.format({"Valor mensual": lambda v: clp(v)}), use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay costos fijos registrados.")
    st.metric("Total costos fijos mensuales", clp(db.total_fijos(con)))
    with st.form("nuevo_fijo", clear_on_submit=True):
        a, b, c = st.columns(3)
        d = a.text_input("Descripción"); v = b.number_input("Valor mensual (CLP)", 0.0, step=1000.0); cat = c.text_input("Categoría")
        if st.form_submit_button("Agregar costo fijo"):
            if not d.strip():
                st.error("Ingrese una descripción.")
            elif ejecutar(db.agregar_fijo, con, d.strip(), v, cat):
                st.rerun()
    if fijos:
        sel = st.selectbox("Quitar costo fijo", [f["id"] for f in fijos], format_func=lambda i: next(f"{f['descripcion']} ({clp(f['valor'])})" for f in fijos if f["id"] == i))
        if st.button("🗑️ Quitar"):
            if ejecutar(db.eliminar_fijo, con, sel):
                st.rerun()


# =====================================================================
elif pagina == "🔒 Seguridad":
    st.title("Seguridad")
    st.caption(f"Sesión iniciada como **{usuario['username']}** ({usuario['rol']}).")
    st.subheader("Cambiar mi contraseña")
    form_cambiar_password(usuario)


# =====================================================================
else:
    st.title("Precios rentables")
    if not resultados:
        st.info("Aún no hay productos.")
    else:
        df = df_resultados(resultados)
        filtro = st.multiselect("Filtrar por estado", core.ESTADOS, default=[])
        vista = df[df["Estado"].isin(filtro)] if filtro else df
        st.dataframe(tabla_formateada(vista), use_container_width=True, hide_index=True)
        st.download_button("⬇️ Descargar CSV", vista.to_csv(index=False).encode("utf-8-sig"), "precios_rentables.csv", "text/csv")
        with st.expander("Supuestos de cálculo"):
            st.markdown(
                "- **Precio sugerido** = costo relevante × (1 + markup) ÷ (1 − suma de % sobre la venta).\n"
                "- **Costo relevante** = ingredientes (÷ rendimiento) + envases + otros variables + costo fijo asignado.\n"
                "- **Ganancia** = precio × (1 − % sobre la venta) − costo relevante. **Markup real** = (precio − costo) ÷ costo.\n"
                "- **Margen de contribución** = [precio × (1 − % sobre la venta) − (ingredientes + envases + otros variables)] ÷ precio.\n"
                "- **CMV** = costo de ingredientes ÷ precio.\n"
                "- Comisiones efectivas = tasa × % de ventas que usan ese canal.")
