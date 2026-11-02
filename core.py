"""Lógica de cálculo (sin interfaz). Replica las fórmulas de la planilla de Google Sheets.

Todo es función pura: recibe datos, devuelve resultados. Así se puede probar sin Streamlit.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

# Unidad -> (familia, unidad base, factor a unidad base)
UNIDADES = {
    "kilogramo": ("Masa", "gramo", 1000.0),
    "gramo": ("Masa", "gramo", 1.0),
    "libra": ("Masa", "gramo", 453.592),
    "litro": ("Volumen", "mililitro", 1000.0),
    "mililitro": ("Volumen", "mililitro", 1.0),
    "unidad": ("Conteo", "unidad", 1.0),
    "docena": ("Conteo", "unidad", 12.0),
}

ESTADOS = ["Rentable", "Revisar precio", "Margen insuficiente", "Pérdida",
           "Datos incompletos", "Error en parámetros"]

METODOS_FIJOS = ["Por unidades vendidas", "Monto fijo por unidad", "No asignar"]


@dataclass
class Params:
    """Parámetros editables. Porcentajes como fracción (0.07 = 7%)."""
    impuestos: float = 0.07
    com_tarjeta: float = 0.025
    mix_tarjeta: float = 0.60
    com_delivery: float = 0.20
    mix_delivery: float = 0.25
    markup: float = 0.60
    cmv_obj: float = 0.35
    cm_obj: float = 0.40
    metodo_fijos: str = "Por unidades vendidas"
    fijo_manual_unidad: float = 0.0
    facturacion_mensual: float = 0.0
    tol_cmv: float = 0.0
    tol_precio: float = 0.0
    ganancia_min: float = 0.0

    @property
    def pct_tarjeta_ef(self) -> float:
        return self.com_tarjeta * self.mix_tarjeta

    @property
    def pct_delivery_ef(self) -> float:
        return self.com_delivery * self.mix_delivery

    @property
    def suma_pct(self) -> float:
        return self.impuestos + self.pct_tarjeta_ef + self.pct_delivery_ef

    @property
    def denominador(self) -> float:
        return 1.0 - self.suma_pct


def unidad_base(unidad: str) -> Optional[str]:
    u = UNIDADES.get(unidad)
    return u[1] if u else None


def unidades_compatibles(unidad_base_insumo: str) -> list[str]:
    return [u for u, (_, b, _) in UNIDADES.items() if b == unidad_base_insumo]


def costo_unidad_base(precio_total: float, cantidad: float, unidad_compra: str) -> Optional[float]:
    """Precio total ÷ (cantidad comprada × factor). None si faltan datos o son inválidos."""
    if unidad_compra not in UNIDADES or not cantidad or cantidad <= 0 or precio_total is None or precio_total < 0:
        return None
    return precio_total / (cantidad * UNIDADES[unidad_compra][2])


def linea_receta(cantidad: float, unidad: str, insumo: Optional[dict]) -> tuple[Optional[float], Optional[float], str]:
    """Devuelve (cantidad_en_base, costo_linea, estado). estado == 'OK' si todo está bien."""
    if insumo is None:
        return None, None, "Insumo no encontrado"
    if not cantidad or cantidad <= 0 or unidad not in UNIDADES:
        return None, None, "Falta cantidad/unidad"
    base_ins = unidad_base(insumo["unidad_compra"])
    if unidad_base(unidad) != base_ins:
        return None, None, "Unidad incompatible"
    c_base = costo_unidad_base(insumo["precio_total"], insumo["cantidad"], insumo["unidad_compra"])
    if c_base is None:
        return None, None, "Insumo sin costo"
    q_base = cantidad * UNIDADES[unidad][2]
    return q_base, q_base * c_base, "OK"


def costo_fijo_por_unidad(p: Params, total_fijos: float, unidades_totales: float) -> float:
    if p.metodo_fijos == "Por unidades vendidas":
        return total_fijos / unidades_totales if unidades_totales > 0 else 0.0
    if p.metodo_fijos == "Monto fijo por unidad":
        return p.fijo_manual_unidad or 0.0
    return 0.0


def precio_sugerido(costo_relevante: float, p: Params) -> tuple[Optional[float], Optional[str]]:
    """Precio = costo × (1 + markup) / (1 − suma de % sobre la venta). Devuelve (precio, mensaje_error)."""
    if p.denominador <= 0:
        return None, "Error: % sobre venta ≥ 100%"
    if costo_relevante <= 0:
        return None, "Sin costos"
    return costo_relevante * (1 + p.markup) / p.denominador, None


@dataclass
class Resultado:
    codigo: str
    nombre: str
    costo_ingredientes: float
    costo_envases: float
    otros_variables: float
    costos_fijos: float
    costo_relevante: float
    pct_impuestos: float
    pct_tarjeta: float
    pct_delivery: float
    markup_deseado: float
    precio_sugerido: Optional[float]
    mensaje_precio: Optional[str]
    precio_actual: Optional[float]
    markup_real: Optional[float]
    ganancia_unidad: Optional[float]
    margen_contribucion: Optional[float]      # fracción del precio
    margen_contribucion_clp: Optional[float]
    cmv: Optional[float]
    estado: str
    lineas: int = 0
    lineas_con_problemas: int = 0


def calcular_producto(prod: dict, lineas: list[dict], insumos: dict[str, dict],
                      p: Params, costo_fijo_unit: float) -> Resultado:
    """prod: dict con codigo, nombre, rendimiento, envase, otros_var, precio_actual.
    lineas: dicts con insumo, cantidad, unidad. insumos: codigo -> dict del insumo."""
    total_receta, problemas = 0.0, 0
    for ln in lineas:
        _, costo, est = linea_receta(ln["cantidad"], ln["unidad"], insumos.get(ln["insumo"]))
        if est == "OK":
            total_receta += costo
        else:
            problemas += 1
    rend = prod.get("rendimiento") or 0
    rend = rend if rend > 0 else 1.0
    c_ing = total_receta / rend
    envase = float(prod.get("envase") or 0)
    otros = float(prod.get("otros_var") or 0)
    relev = c_ing + envase + otros + costo_fijo_unit
    sug, msg = precio_sugerido(relev, p)
    precio = prod.get("precio_actual")
    precio = precio if precio and precio > 0 else None

    completo = bool(lineas) and problemas == 0 and c_ing > 0 and precio is not None
    cargos = p.suma_pct
    markup_real = ganancia = cm = cm_clp = cmv = None
    if completo and relev > 0:
        markup_real = (precio - relev) / relev
    if completo:
        ganancia = precio * (1 - cargos) - relev
        cm_clp = precio * (1 - cargos) - (c_ing + envase + otros)
        cm = cm_clp / precio
        cmv = c_ing / precio

    if p.denominador <= 0:
        estado = "Error en parámetros"
    elif not completo or relev <= 0:
        estado = "Datos incompletos"
    elif ganancia < p.ganancia_min:
        estado = "Pérdida"
    elif cm < p.cm_obj:
        estado = "Margen insuficiente"
    elif precio < sug * (1 - p.tol_precio) or cmv > p.cmv_obj + p.tol_cmv:
        estado = "Revisar precio"
    else:
        estado = "Rentable"

    return Resultado(prod["codigo"], prod["nombre"], c_ing, envase, otros, costo_fijo_unit, relev,
                     p.impuestos, p.pct_tarjeta_ef, p.pct_delivery_ef, p.markup, sug, msg, precio,
                     markup_real, ganancia, cm, cm_clp, cmv, estado, len(lineas), problemas)


def calcular_todo(productos: list[dict], recetas: list[dict], insumos: dict[str, dict],
                  total_fijos: float, p: Params) -> list[Resultado]:
    unidades_tot = sum(float(x.get("unidades_mes") or 0) for x in productos)
    fijo_u = costo_fijo_por_unidad(p, total_fijos, unidades_tot)
    por_prod: dict[str, list[dict]] = {}
    for ln in recetas:
        por_prod.setdefault(ln["producto"], []).append(ln)
    return [calcular_producto(pr, por_prod.get(pr["codigo"], []), insumos, p, fijo_u) for pr in productos]
