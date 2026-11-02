"""Pruebas: verifican que la app calcula igual que la planilla (valores de la verificación en LibreOffice)."""
import copy, pytest
import core, db
from core import Params

def build():
    con = db.connect(":memory:"); db.sembrar_ejemplo(con); return con

def run(con, p=None):
    p = p or db.get_params(con)
    return {r.codigo: r for r in core.calcular_todo(db.listar_productos(con), db.todas_lineas(con), db.insumos_dict(con), db.total_fijos(con), p)}

def test_conversion_kg_a_gramo():
    assert core.costo_unidad_base(5500, 1, "kilogramo") == 5.5

def test_valores_de_la_planilla():
    r = run(build())
    p1 = r["P-001"]
    assert round(p1.costo_ingredientes, 2) == 1375.8 and round(p1.precio_sugerido, 2) == 4276.83
    assert round(p1.ganancia_unidad, 2) == 2869.19 and round(p1.margen_contribucion, 2) == 0.56 and p1.estado == "Rentable"
    assert r["P-002"].estado == "Revisar precio" and round(r["P-002"].precio_sugerido, 2) == 4754.43
    assert r["P-003"].estado == "Margen insuficiente" and round(r["P-003"].ganancia_unidad, 2) == 87.49
    assert r["P-004"].estado == "Pérdida" and round(r["P-004"].ganancia_unidad, 2) == -37.36
    assert r["P-005"].estado == "Datos incompletos" and r["P-005"].cmv is None

def test_fijo_por_unidad():
    con = build(); fu = core.costo_fijo_por_unidad(db.get_params(con), db.total_fijos(con), 3300)
    assert round(fu, 2) == 486.36

def test_escenario_nuevo_insumo_y_cambio_precio():
    con = build()
    db.guardar_insumo(con, dict(codigo="INS-099", nombre="Mozz prueba", categoria="Lácteos", proveedor="", unidad_compra="kilogramo", cantidad=2, precio_total=11000, obs=""))
    assert db.insumos_dict(con)["INS-099"] and core.costo_unidad_base(11000, 2, "kilogramo") == 5.5
    db.guardar_insumo(con, {**db.insumos_dict(con)["INS-002"], "precio_total": 11000}, nuevo=False)
    assert round(run(con)["P-001"].costo_ingredientes, 1) == 2200.8

def test_cambio_cantidad_receta():
    con = build(); lid = [l for l in db.lineas_producto(con, "P-001") if l["insumo"] == "INS-002"][0]["id"]
    db.eliminar_linea(con, lid); db.agregar_linea(con, "P-001", "INS-002", 300, "gramo")
    assert round(run(con)["P-001"].costo_ingredientes, 1) == 2200.8

def test_comision_cambia_precio_sugerido():
    con = build(); p = db.get_params(con); p.com_delivery = 0.30
    r = run(con, p)["P-001"]; assert round(r.precio_sugerido, 2) == round(r.costo_relevante * 1.6 / (1 - 0.07 - 0.015 - 0.075), 2)

def test_precio_actual_cambia_ganancia():
    con = build(); pr = {**db.listar_productos(con)[0], "precio_actual": 4500}; db.guardar_producto(con, pr, nuevo=False)
    r = run(con)["P-001"]; assert round(r.ganancia_unidad, 2) == round(4500 * 0.865 - r.costo_relevante, 2)

def test_precio_cero():
    con = build(); db.guardar_producto(con, {**db.listar_productos(con)[0], "precio_actual": 0}, nuevo=False)
    r = run(con)["P-001"]; assert r.estado == "Datos incompletos" and r.cmv is None and r.ganancia_unidad is None

def test_porcentajes_100_o_mas():
    con = build(); p = db.get_params(con); p.impuestos, p.com_tarjeta, p.mix_tarjeta, p.mix_delivery = 0.85, 0.15, 1.0, 0.0
    r = run(con, p)["P-001"]; assert r.precio_sugerido is None and "Error" in r.mensaje_precio and r.estado == "Error en parámetros"

def test_datos_faltantes_y_unidad_incompatible():
    con = build()
    db.agregar_linea(con, "P-004", "INS-014", 100, "mililitro")      # limón (masa) en ml
    r = run(con)["P-004"]; assert r.lineas_con_problemas == 1 and r.estado == "Datos incompletos"
    assert core.linea_receta(100, "mililitro", db.insumos_dict(con)["INS-014"])[2] == "Unidad incompatible"

def test_codigo_duplicado_rechazado():
    import sqlite3
    con = build()
    with pytest.raises(sqlite3.IntegrityError):
        db.guardar_insumo(con, dict(codigo="INS-001", nombre="x", categoria="", proveedor="", unidad_compra="gramo", cantidad=1, precio_total=1, obs=""))

def test_no_borrar_insumo_en_uso():
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError): db.eliminar_insumo(build(), "INS-002")

def test_params_se_guardan():
    con = build(); p = db.get_params(con); p.markup = 0.75; p.metodo_fijos = "No asignar"; db.save_params(con, p)
    q = db.get_params(con); assert q.markup == 0.75 and q.metodo_fijos == "No asignar"
