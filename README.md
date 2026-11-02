# Calculadora de Costos y Precios Rentables (Streamlit)

## Ejecutar
```
pip install -r requirements.txt
streamlit run app.py
```
La base SQLite se crea sola en `data/costos.db` (o define `COSTOS_DB=/ruta/costos.db`).
La primera vez se cargan datos de ejemplo FICTICIOS; para empezar limpio, borra `data/costos.db`
y elimina la llamada `db.sembrar_ejemplo(con)` en `app.py`.

## Estructura
- `core.py`  — fórmulas (unidades, costo de receta, precio sugerido, ganancia, markup, margen, CMV, estado). Sin interfaz.
- `db.py`    — SQLite: tablas, restricciones (códigos únicos, cantidades > 0, no borrar insumos en uso) y datos de ejemplo.
- `app.py`   — pantallas: Dashboard, Productos y recetas, Insumos, Parámetros, Precios rentables.
- `test_core.py` — 13 pruebas que reproducen los valores de la planilla y los 9 escenarios.

## Pruebas
`pip install pytest && pytest -q`

## Pendiente / decisiones por confirmar
- Sin usuarios ni contraseña (un solo usuario). Si se aloja en internet, agregar autenticación.
- Una sola base: si dos personas editan a la vez, SQLite lo soporta para uso liviano.
