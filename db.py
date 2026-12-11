"""Capa de datos sobre Supabase (PostgreSQL). Misma interfaz que usaba app.py con SQLite.

- connect(): cliente Supabase único (st.cache_resource).
- Lecturas: st.cache_data (se invalidan con st.cache_data.clear() tras cada escritura).
- Escrituras: directas a Supabase + limpieza de caché.
Los errores de Postgres se propagan como postgrest.exceptions.APIError (app.py los traduce).
"""
import datetime as dt
import hashlib
import hmac
import secrets
from dataclasses import asdict

import streamlit as st
from supabase import Client, create_client

import core

CATEGORIAS = ["Lácteos", "Carnes", "Verduras", "Frutas", "Secos / Abarrotes", "Despensa",
              "Panadería", "Bebidas", "Envases", "Otros"]

PARAM_FIELDS = ["impuestos", "com_tarjeta", "mix_tarjeta", "com_delivery", "mix_delivery", "markup", "cmv_obj",
                "cm_obj", "metodo_fijos", "fijo_manual_unidad", "facturacion_mensual", "tol_cmv", "tol_precio",
                "ganancia_min"]
_TTL = 300  # segundos; red de seguridad si alguien modifica la base desde fuera de la app


@st.cache_resource
def connect() -> Client:
    cfg = st.secrets["supabase"]
    return create_client(cfg["url"], cfg["key"])


# ---------- utilidades ----------
def _clear():
    st.cache_data.clear()


def _f(row, keys):
    r = dict(row)
    for k in keys:
        if r.get(k) is not None:
            r[k] = float(r[k])
    return r


def _select_all(con, table, order="id"):
    """Lee todas las filas (Supabase limita a 1000 por consulta)."""
    out, start, step = [], 0, 1000
    while True:
        data = con.table(table).select("*").order(order).range(start, start + step - 1).execute().data or []
        out += data
        if len(data) < step:
            return out
        start += step


# ---------- insumos ----------
@st.cache_data(ttl=_TTL, show_spinner=False)
def listar_insumos(_con):
    return [_f(r, ("cantidad", "precio_total")) for r in _select_all(_con, "insumos", "codigo")]


def insumos_dict(con):
    return {r["codigo"]: r for r in listar_insumos(con)}


def listar_categorias(con):
    usadas = {r["categoria"] for r in listar_insumos(con) if r.get("categoria")}
    return sorted(set(CATEGORIAS) | usadas)


def guardar_insumo(con, d, nuevo=True):
    d = dict(d)
    d["fecha"] = dt.date.today().isoformat()
    if nuevo:
        con.table("insumos").insert(d).execute()
    else:
        con.table("insumos").update({k: v for k, v in d.items() if k != "codigo"}).eq("codigo", d["codigo"]).execute()
    _clear()


def eliminar_insumo(con, codigo):
    con.table("insumos").delete().eq("codigo", codigo).execute()  # falla (23503) si está en una receta
    _clear()


# ---------- productos ----------
@st.cache_data(ttl=_TTL, show_spinner=False)
def listar_productos(_con):
    return [_f(r, ("rendimiento", "envase", "otros_var", "unidades_mes", "precio_actual"))
            for r in _select_all(_con, "productos", "codigo")]


def guardar_producto(con, d, nuevo=True):
    d = dict(d)
    if nuevo:
        con.table("productos").insert(d).execute()
    else:
        con.table("productos").update({k: v for k, v in d.items() if k != "codigo"}).eq("codigo", d["codigo"]).execute()
    _clear()


def eliminar_producto(con, codigo):
    con.table("productos").delete().eq("codigo", codigo).execute()  # las líneas se borran por CASCADE
    _clear()


# ---------- recetas ----------
@st.cache_data(ttl=_TTL, show_spinner=False)
def todas_lineas(_con):
    return [_f(r, ("cantidad",)) for r in _select_all(_con, "recetas", "id")]


def lineas_producto(con, codigo):
    return [l for l in todas_lineas(con) if l["producto"] == codigo]


def agregar_linea(con, producto, insumo, cantidad, unidad):
    con.table("recetas").insert({"producto": producto, "insumo": insumo, "cantidad": cantidad, "unidad": unidad}).execute()
    _clear()


def eliminar_linea(con, linea_id):
    con.table("recetas").delete().eq("id", linea_id).execute()
    _clear()


# ---------- costos fijos ----------
@st.cache_data(ttl=_TTL, show_spinner=False)
def listar_fijos(_con):
    return [_f(r, ("valor",)) for r in _select_all(_con, "costos_fijos", "id")]


def total_fijos(con):
    return float(sum(f["valor"] for f in listar_fijos(con)))


def agregar_fijo(con, descripcion, valor, categoria):
    con.table("costos_fijos").insert({"descripcion": descripcion, "valor": valor, "categoria": categoria or None}).execute()
    _clear()


def eliminar_fijo(con, fijo_id):
    con.table("costos_fijos").delete().eq("id", fijo_id).execute()
    _clear()


# ---------- parámetros ----------
@st.cache_data(ttl=_TTL, show_spinner=False)
def _params_row(_con):
    rows = _con.table("parametros").select("*").eq("id", 1).execute().data
    return rows[0] if rows else None


def get_params(con):
    r = _params_row(con)
    if r is None:  # estado vacío: aún no se han guardado parámetros -> valores por defecto de core.Params
        return core.Params()
    p = core.Params()
    for k in PARAM_FIELDS:
        if r.get(k) is None:
            continue
        setattr(p, k, r[k] if k == "metodo_fijos" else float(r[k]))
    if p.metodo_fijos not in core.METODOS_FIJOS:
        p.metodo_fijos = core.METODOS_FIJOS[0]
    return p


def save_params(con, p):
    row = {k: v for k, v in asdict(p).items() if k in PARAM_FIELDS}
    row["id"] = 1
    con.table("parametros").upsert(row).execute()
    _clear()


# ---------- usuarios y contraseñas ----------
# Formatos de hash soportados:
#   "pbkdf2_sha256$<iteraciones>$<sal>$<hex>"  -> formato actual (SHA-256 con sal e iteraciones, vía hashlib)
#   "<64 hex>"                                 -> SHA-256 simple (el admin inicial del SQL); se mejora solo al iniciar sesión
_ITER = 200_000
MIN_PASSWORD = 8


def hash_password(password: str) -> str:
    sal = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(sal), _ITER).hex()
    return f"pbkdf2_sha256${_ITER}${sal}${h}"


def verificar_password(password: str, almacenado: str) -> bool:
    try:
        if almacenado.startswith("pbkdf2_sha256$"):
            _, it, sal, h = almacenado.split("$")
            calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(sal), int(it)).hex()
            return hmac.compare_digest(calc, h)
        return hmac.compare_digest(hashlib.sha256(password.encode("utf-8")).hexdigest(), almacenado)
    except Exception:
        return False


def _usuario_row(con, username):
    # Sin caché: las credenciales siempre se leen frescas desde Supabase.
    rows = con.table("usuarios").select("*").eq("username", username).limit(1).execute().data
    return rows[0] if rows else None


def autenticar(con, username: str, password: str):
    """Devuelve {'username','nombre','rol','debe_cambiar'} si las credenciales son válidas; si no, None."""
    u = (username or "").strip().lower()
    row = _usuario_row(con, u) if u else None
    # Si el usuario no existe, igual se calcula un hash para no revelar (por tiempo) qué usuarios existen.
    if row is None:
        verificar_password(password or "", "pbkdf2_sha256$%d$%s$%s" % (_ITER, "00" * 16, "00" * 32))
        return None
    if not verificar_password(password or "", row["password_hash"]):
        return None
    if not row["password_hash"].startswith("pbkdf2_sha256$"):  # mejora el hash antiguo al primer ingreso
        con.table("usuarios").update({"password_hash": hash_password(password)}).eq("username", u).execute()
    return {"username": row["username"], "nombre": row["nombre"], "rol": row["rol"], "debe_cambiar": bool(row["debe_cambiar"])}


def cambiar_password(con, username: str, actual: str, nueva: str) -> None:
    """Cambia la contraseña. Lanza ValueError con un mensaje legible si algo no corresponde."""
    row = _usuario_row(con, username)
    if row is None or not verificar_password(actual or "", row["password_hash"]):
        raise ValueError("La contraseña actual no es correcta.")
    if len(nueva or "") < MIN_PASSWORD:
        raise ValueError(f"La nueva contraseña debe tener al menos {MIN_PASSWORD} caracteres.")
    if nueva == actual:
        raise ValueError("La nueva contraseña debe ser distinta de la actual.")
    con.table("usuarios").update({"password_hash": hash_password(nueva), "debe_cambiar": False}).eq("username", username).execute()
