"""Persistencia en SQLite. Sin dependencias externas."""
from __future__ import annotations
import os, sqlite3, datetime
from dataclasses import asdict, fields
from core import Params

DB_PATH = os.environ.get("COSTOS_DB", os.path.join(os.path.dirname(__file__), "data", "costos.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS insumos(
  codigo TEXT PRIMARY KEY, nombre TEXT NOT NULL, categoria TEXT, proveedor TEXT,
  unidad_compra TEXT NOT NULL, cantidad REAL NOT NULL CHECK(cantidad > 0),
  precio_total REAL NOT NULL CHECK(precio_total >= 0), fecha TEXT, obs TEXT);
CREATE TABLE IF NOT EXISTS productos(
  codigo TEXT PRIMARY KEY, nombre TEXT NOT NULL, rendimiento REAL NOT NULL DEFAULT 1 CHECK(rendimiento > 0),
  envase REAL NOT NULL DEFAULT 0, otros_var REAL NOT NULL DEFAULT 0, unidades_mes REAL NOT NULL DEFAULT 0,
  precio_actual REAL NOT NULL DEFAULT 0, obs TEXT);
CREATE TABLE IF NOT EXISTS recetas(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  producto TEXT NOT NULL REFERENCES productos(codigo) ON DELETE CASCADE ON UPDATE CASCADE,
  insumo TEXT NOT NULL REFERENCES insumos(codigo) ON UPDATE CASCADE,
  cantidad REAL NOT NULL CHECK(cantidad > 0), unidad TEXT NOT NULL, obs TEXT);
CREATE TABLE IF NOT EXISTS costos_fijos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, descripcion TEXT NOT NULL,
  valor REAL NOT NULL CHECK(valor >= 0), categoria TEXT);
CREATE TABLE IF NOT EXISTS params(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categorias(nombre TEXT PRIMARY KEY);
"""

CATEGORIAS = ["Lácteos", "Carnes", "Verduras", "Frutas", "Secos / Abarrotes", "Despensa",
              "Panadería", "Bebidas", "Envases", "Otros"]


def connect(path: str = DB_PATH) -> sqlite3.Connection:
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con


def rows(con, sql, args=()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, args).fetchall()]


# ---- Parámetros ----
def get_params(con) -> Params:
    saved = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM params")}
    p = Params()
    for f in fields(Params):
        if f.name in saved:
            v = saved[f.name]
            setattr(p, f.name, v if f.type in ("str", str) else float(v))
    return p


def save_params(con, p: Params) -> None:
    with con:
        for k, v in asdict(p).items():
            con.execute("INSERT INTO params(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))


# ---- Insumos ----
def listar_insumos(con): return rows(con, "SELECT * FROM insumos ORDER BY codigo")
def insumos_dict(con): return {r["codigo"]: r for r in listar_insumos(con)}

def guardar_insumo(con, d: dict, nuevo: bool = True) -> None:
    d = {**d, "fecha": d.get("fecha") or datetime.date.today().isoformat()}
    with con:
        if nuevo:
            con.execute("INSERT INTO insumos(codigo,nombre,categoria,proveedor,unidad_compra,cantidad,precio_total,fecha,obs) "
                        "VALUES(:codigo,:nombre,:categoria,:proveedor,:unidad_compra,:cantidad,:precio_total,:fecha,:obs)", d)
        else:
            con.execute("UPDATE insumos SET nombre=:nombre,categoria=:categoria,proveedor=:proveedor,unidad_compra=:unidad_compra,"
                        "cantidad=:cantidad,precio_total=:precio_total,fecha=:fecha,obs=:obs WHERE codigo=:codigo", d)

def eliminar_insumo(con, codigo: str) -> None:
    """Falla (IntegrityError) si el insumo se usa en alguna receta."""
    with con:
        con.execute("DELETE FROM insumos WHERE codigo=?", (codigo,))


# ---- Productos ----
def listar_productos(con): return rows(con, "SELECT * FROM productos ORDER BY codigo")

def guardar_producto(con, d: dict, nuevo: bool = True) -> None:
    with con:
        if nuevo:
            con.execute("INSERT INTO productos(codigo,nombre,rendimiento,envase,otros_var,unidades_mes,precio_actual,obs) "
                        "VALUES(:codigo,:nombre,:rendimiento,:envase,:otros_var,:unidades_mes,:precio_actual,:obs)", d)
        else:
            con.execute("UPDATE productos SET nombre=:nombre,rendimiento=:rendimiento,envase=:envase,otros_var=:otros_var,"
                        "unidades_mes=:unidades_mes,precio_actual=:precio_actual,obs=:obs WHERE codigo=:codigo", d)

def eliminar_producto(con, codigo: str) -> None:
    with con:
        con.execute("DELETE FROM productos WHERE codigo=?", (codigo,))   # borra su receta (CASCADE)


# ---- Recetas ----
def lineas_producto(con, codigo): return rows(con, "SELECT * FROM recetas WHERE producto=? ORDER BY id", (codigo,))
def todas_lineas(con): return rows(con, "SELECT * FROM recetas ORDER BY id")

def agregar_linea(con, producto, insumo, cantidad, unidad, obs="") -> None:
    with con:
        con.execute("INSERT INTO recetas(producto,insumo,cantidad,unidad,obs) VALUES(?,?,?,?,?)", (producto, insumo, cantidad, unidad, obs))

def eliminar_linea(con, id_: int) -> None:
    with con:
        con.execute("DELETE FROM recetas WHERE id=?", (id_,))


# ---- Costos fijos ----
def listar_fijos(con): return rows(con, "SELECT * FROM costos_fijos ORDER BY id")
def total_fijos(con) -> float: return float(con.execute("SELECT COALESCE(SUM(valor),0) FROM costos_fijos").fetchone()[0])

def agregar_fijo(con, descripcion, valor, categoria="") -> None:
    with con:
        con.execute("INSERT INTO costos_fijos(descripcion,valor,categoria) VALUES(?,?,?)", (descripcion, valor, categoria))

def eliminar_fijo(con, id_: int) -> None:
    with con:
        con.execute("DELETE FROM costos_fijos WHERE id=?", (id_,))


# ---- Categorías ----
def listar_categorias(con): return [r["nombre"] for r in con.execute("SELECT nombre FROM categorias ORDER BY nombre")]


# ---- Datos de ejemplo (FICTICIOS) ----
def sembrar_ejemplo(con) -> None:
    if con.execute("SELECT COUNT(*) FROM insumos").fetchone()[0] or con.execute("SELECT COUNT(*) FROM productos").fetchone()[0]:
        return
    with con:
        for c in CATEGORIAS:
            con.execute("INSERT OR IGNORE INTO categorias(nombre) VALUES(?)", (c,))
    ins = [("INS-001","Harina de trigo","Secos / Abarrotes","kilogramo",25,28000),("INS-002","Queso mozzarella","Lácteos","kilogramo",1,5500),
           ("INS-003","Salsa de tomate","Despensa","litro",1,2800),("INS-004","Levadura seca","Secos / Abarrotes","gramo",500,4500),
           ("INS-005","Aceite de oliva","Despensa","litro",1,6500),("INS-006","Sal","Secos / Abarrotes","kilogramo",1,600),
           ("INS-007","Carne molida","Carnes","kilogramo",1,7800),("INS-008","Pan de hamburguesa","Panadería","docena",1,3600),
           ("INS-009","Queso cheddar laminado","Lácteos","unidad",20,3000),("INS-010","Lechuga","Verduras","kilogramo",1,1800),
           ("INS-011","Tomate","Verduras","kilogramo",1,1500),("INS-012","Papas","Verduras","kilogramo",10,7000),
           ("INS-013","Cebolla","Verduras","kilogramo",1,900),("INS-014","Limón","Frutas","kilogramo",1,1600),
           ("INS-015","Azúcar","Secos / Abarrotes","kilogramo",1,1100)]
    for c, n, cat, u, q, pr in ins:
        guardar_insumo(con, dict(codigo=c, nombre=n, categoria=cat, proveedor="Proveedor Ejemplo", unidad_compra=u,
                                 cantidad=q, precio_total=pr, fecha="2026-10-28", obs="EJEMPLO FICTICIO"))
    prods = [("P-001","Pizza Margarita",1,450,0,600,5990),("P-002","Hamburguesa Clásica",1,250,100,1000,4900),
             ("P-003","Porción de Papas Fritas",1,150,0,900,1490),("P-004","Limonada 500 ml",1,180,0,700,1000),
             ("P-005","Pizza Pepperoni (sin ficha)",1,450,0,100,6490)]
    for c, n, rd, en, ov, un, pr in prods:
        guardar_producto(con, dict(codigo=c, nombre=n, rendimiento=rd, envase=en, otros_var=ov, unidades_mes=un, precio_actual=pr, obs="EJEMPLO FICTICIO"))
    rec = [("P-001","INS-001",0.2,"kilogramo"),("P-001","INS-004",4,"gramo"),("P-001","INS-005",10,"mililitro"),("P-001","INS-006",3,"gramo"),
           ("P-001","INS-003",80,"mililitro"),("P-001","INS-002",150,"gramo"),("P-002","INS-008",1,"unidad"),("P-002","INS-007",150,"gramo"),
           ("P-002","INS-009",1,"unidad"),("P-002","INS-010",20,"gramo"),("P-002","INS-011",40,"gramo"),("P-002","INS-013",20,"gramo"),
           ("P-003","INS-012",250,"gramo"),("P-003","INS-005",60,"mililitro"),("P-004","INS-014",120,"gramo"),("P-004","INS-015",40,"gramo")]
    for pc, ic, q, u in rec: agregar_linea(con, pc, ic, q, u)
    for d, v in [("Arriendo",900000),("Electricidad y gas",250000),("Contabilidad",150000),("Internet y telefonía",45000),
                 ("Patentes y permisos",60000),("Marketing",120000),("Mantención de equipos",80000)]:
        agregar_fijo(con, d, v, "EJEMPLO FICTICIO")
    save_params(con, Params())
