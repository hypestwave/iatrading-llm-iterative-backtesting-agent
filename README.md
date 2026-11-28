# IATRADING v2: agente iterativo con Ollama (qwen2.5:3b)

Un modelo local elige en cada iteración una acción (descargar datos, estadísticas, backtest...) y el sistema la ejecuta con herramientas probadas. El modelo **no escribe código**. Todo es backtesting y paper trading: no opera dinero real.

Carpeta del proyecto: `C:\Users\HYPESTDAW\Desktop\IATRADING`

## Archivos

| Archivo | Función |
|---|---|
| `agente_iatrading.py` | Bucle: llama a Ollama, ejecuta la acción elegida, guarda informe y memoria |
| `iatrading_ui.py` | Interfaz de escritorio: inicio/parada, estado del servicio y modelo, fuentes y registro en vivo |
| `iniciar_ui.bat` | Abre la interfaz de escritorio con el entorno Python recomendado |
| `herramientas.py` | Acciones: descargar, estadísticas, backtests (cruce de medias, RSI, estacionalidad), noticias, FRED |
| `prompt_sistema.md` | Instrucciones del modelo |
| `iniciar_iatrading.bat` | Lanzador con reinicio automático (usa `C:\iatrading_venv` si existe) |
| `config\.env` | Claves de APIs (no se incluye aquí; ver más abajo) |

## Instalación (una sola vez)

1. Ollama activo con el modelo: `ollama list` debe mostrar `qwen2.5:3b`.
2. Entorno Python 3.12 (Python 3.14 da fallos con NumPy):
   ```powershell
   winget install Python.Python.3.12
   py -3.12 -m venv C:\iatrading_venv
   C:\iatrading_venv\Scripts\python.exe -m pip install -r requirements.txt
   C:\iatrading_venv\Scripts\python.exe -c "import numpy, pandas, yfinance; print(numpy.__version__, pandas.__version__)"
   ```
   El entorno queda fuera del proyecto para no consumir el tope de 2 GB.
3. Copiar los 4 archivos a `C:\Users\HYPESTDAW\Desktop\IATRADING`.
4. Crear `C:\Users\HYPESTDAW\Desktop\IATRADING\config\.env` con una línea por clave y los límites de recursos:
   ```
   FRED_API_KEY=...
   ALPHAVANTAGE_KEY=...
   FINNHUB_KEY=...
   ALPACA_ENDPOINT=https://paper-api.alpaca.markets/v2
   ALPACA_KEY=...
   ALPACA_SECRET=...
   IATRADING_CPU_FRACTION=0.5
   IATRADING_GPU_LAYERS=-1
   ```
   Sin claves el agente funciona igualmente con `yfinance`.
   Puedes partir de `config\.env.example`; el archivo real está excluido de Git.
   `IATRADING_CPU_FRACTION` limita los hilos de Ollama a esa fracción de los procesadores lógicos (en este equipo, 2 de 4). `IATRADING_GPU_LAYERS=-1` solicita a Ollama el máximo de capas GPU que pueda asignar. Esto se aplica a la inferencia de Ollama; no es un límite duro de CPU para todo el proceso de Windows. Confirma el uso real con `ollama ps` (ahora mismo el modelo aparece como `100% CPU`, así que no hay aceleración GPU activa).

## Ejecución

### Interfaz de escritorio

Abre `iniciar_ui.bat` o ejecuta `python iatrading_ui.py`. La ventana indica si Ollama responde, si el modelo está instalado, qué claves de fuente están configuradas, la última iteración y el uso CPU/GPU que reporta `ollama ps`. La presencia de una clave no confirma que el proveedor externo esté disponible; eso se valida al ejecutar una acción que lo consulte. El botón **Detener** solicita cerrar al terminar la iteración en curso.

```powershell
cd C:\Users\HYPESTDAW\Desktop\IATRADING
.\iniciar_iatrading.bat
```
- Al arrancar debe mostrar `Usando: C:\iatrading_venv\Scripts\python.exe`, `Carpeta:` y `Fuentes:`.
- Cada iteración imprime `Iteración N: <acción> {parámetros}`.
- Detener: Ctrl+C. Al reiniciar retoma desde `memoria\estado.json` y `memoria\memoria.md`.
- Para empezar de cero: borrar el contenido de `informes\`, `logs\` y `memoria\`.

## Qué se guarda

- `informes\informe_XXXX.md`: acción, resultado real y la interpretación (no verificada) del modelo. **Esto es lo que debes revisar.** Se conservan los últimos 40.
- `memoria\memoria.md`: notas del modelo, condensadas cada 5 iteraciones (quedan 3 copias antiguas).
- `datos\precios.csv`: precios descargados. `datos\experimentos.csv`: registro de todos los backtests.
- Las escrituras de informes, memoria y estado se hacen mediante archivo temporal y reemplazo atómico. Si el estado o la memoria no se pueden leer, el agente recupera el estado desde el último informe válido y la memoria desde la copia más reciente; las filas corruptas de experimentos se descartan al iniciar.
- El agente omite automáticamente los backtests con el mismo ticker, regla y parámetros ya registrados. La comisión y el split no convierten la misma regla en un experimento distinto.
- Tope total de la carpeta: 2 GB; si se supera, el agente se detiene.

## Acciones disponibles

`descargar`, `estadisticas`, `backtest_cruce`, `backtest_rsi`, `backtest_estacional`, `noticias`, `fred`, `resumen_experimentos`.

Los backtests dividen 70 % entrenamiento y 30 % prueba fuera de muestra, cobran comisión, operan al día siguiente de la señal y comparan contra comprar y mantener. Con menos de 30 cambios de posición fuera de muestra el veredicto es "no concluyente".

## Qué revisar en cada informe

1. ¿La acción corrió sin `[ERROR ...]`? ¿El modelo repite la misma acción o el mismo error?
2. ¿Hay informes `FALLO DE FORMATO`? Si son frecuentes, el 3B es insuficiente: probar un Qwen mayor.
3. ¿Un resultado "bueno" se mantiene en otros activos y con parámetros vecinos? Un solo Sharpe alto entre muchas pruebas suele ser azar.

## Seguridad

- Ninguna clave de broker con dinero real debe conectarse a este agente.
- `config\.env` no se comparte ni se pega en chats; si se expone, regenerar las claves.
- Nada de esto es asesoría financiera.

## Versionamiento

El repositorio contiene el código y la documentación. Datos descargados, informes, logs, memoria de ejecución, archivos `.env` y el ZIP local se excluyen mediante `.gitignore`.
