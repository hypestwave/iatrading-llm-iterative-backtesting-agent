# IATRADING

**Agente local de investigación cuantitativa y backtesting walk-forward.** Ollama propone una acción y parámetros; Python ejecuta cálculos deterministas y conserva los resultados reproducibles. El proyecto no envía órdenes ni debe conectarse a una cuenta con dinero real.

## Proyecto

- **Creador:** Dario Alejandro Vasquez Vega
- **Contacto:** hypestwave@gmail.com
- **Repositorio:** [hypestwave/iatrading-llm-iterative-backtesting-agent](https://github.com/hypestwave/iatrading-llm-iterative-backtesting-agent)
- **Estado:** investigación en backtesting y captura prospectiva de noticias; sin estrategia validada para operar.

El objetivo es encontrar evidencia basada en datos y reportar también resultados negativos. Ningún backtest demuestra que una estrategia vaya a ser rentable en el futuro.

## Inicio en Windows

1. Instala Ollama y descarga el modelo `qwen2.5:3b`.
2. Usa Python 3.12 y crea el entorno recomendado:

   ```powershell
   py -3.12 -m venv C:\iatrading_venv
   C:\iatrading_venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Copia `config\.env.example` a `config\.env` y completa solo las claves que vayas a usar. El archivo real está excluido de Git.
4. Ejecuta `iniciar_ui.bat` para abrir el centro de operaciones; la UI inicia el agente automáticamente.
5. Para instalar el arranque al iniciar sesión en Windows, ejecuta una vez `powershell -ExecutionPolicy Bypass -File .\instalar_inicio_automatico.ps1`. Esto crea un acceso directo solo para el usuario actual en la carpeta Inicio. Para quitarlo, elimina `IATRADING.lnk` de esa carpeta.

## Interfaz y recursos

La interfaz muestra conectividad Ollama, modelo instalado, fuentes configuradas, estado del proceso, uso observado por `ollama ps`, disco e informes en vivo. El panel de log es expandible y conserva hasta 5.000 líneas en pantalla.

Los perfiles **PC en uso** (máximo 2 hilos) y **Toda potencia** (procesadores lógicos disponibles) escriben `IATRADING_CPU_THREADS` en `config\.env`. También se puede introducir un límite manual. El agente relee la configuración antes de cada petición; el nuevo valor entra en la siguiente llamada de Ollama. `IATRADING_GPU_LAYERS=-1` pide a Ollama la asignación dinámica máxima disponible. Estos parámetros regulan inferencia, no crean una cuota estricta de Windows para todo el proceso.

Valores iniciales:

```dotenv
IATRADING_CPU_THREADS=4
IATRADING_CPU_FRACTION=1.0
IATRADING_GPU_LAYERS=-1
```

## Protocolo de investigación

- Descarga precios diarios ajustados con yfinance. La cobertura/universo se puede ampliar con la acción `descargar`.
- Cada backtest usa un tramo inicial de calentamiento y hasta cinco ventanas cronológicas walk-forward fuera de muestra. Cada ventana se inicia y liquida en efectivo.
- Las métricas incluyen CAGR compuesto, volatilidad, Sharpe, Sortino, drawdown, Calmar, VaR/CVaR, actividad, benchmark y fechas de cada ventana.
- Cada cambio de posición paga comisión y slippage. El valor inicial de ambos es 5 puntos básicos; se pueden ajustar en los parámetros del backtest.
- Los resultados se comparan con comprar y mantener. Se requiere consistencia entre periodos y activos; un Sharpe alto aislado no constituye evidencia sólida.
- Toda búsqueda repetida puede sobreajustarse a las ventanas observadas. Reserva datos intactos y realiza paper trading prospectivo antes de siquiera considerar una etapa posterior.

### Noticias y estudios de eventos

La acción `noticias` guarda el titular, fuente, hora de publicación y enlace, y calcula retornos close-to-close D+1/D+3/D+5 contra volatilidad previa. Los snapshots se acumulan solo mientras se ejecuta la captura; yfinance no entrega aquí un archivo histórico completo. `resumen_noticias` agrupa observaciones por sentimiento. El sentimiento de TextBlob es un proxy léxico principalmente inglés.

Los movimientos de 2.5 desviaciones típicas se guardan como **casos para revisión**, no como eventos causalmente significativos. La ventana diaria puede incluir otros factores; una correlación entre titular y retorno no demuestra que la noticia movió el precio. Fuente de noticias: [documentación de yfinance `Ticker.news`](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.html).

## Archivos de ejecución

| Archivo | Contenido |
|---|---|
| `datos/precios.csv` | Precios descargados |
| `datos/experimentos.csv` | Backtests únicos, costos, ventanas OOS y métricas; migración crea respaldo antes de deduplicar el histórico |
| `datos/noticias.csv` | Snapshots de noticias acumulados |
| `datos/eventos_noticias.csv` | Retornos posteriores y volatilidad de referencia |
| `datos/casos_estudio.csv` | Alertas de magnitud para revisión humana |
| `informes/informe_XXXX.md` | Resultado calculado más interpretación no verificada del modelo |
| `memoria/estado.json`, `memoria/memoria.md` | Continuidad del agente y notas de investigación |

Los artefactos y datos locales se excluyen de Git. Se conservan los datos existentes; la migración histórica crea un CSV de respaldo y elimina únicamente filas de experimento repetidas.

## Pruebas

Ejecuta las comprobaciones automatizadas con:

```powershell
C:\iatrading_venv\Scripts\python.exe -m unittest discover -s tests -v
```

La conexión con fuentes externas y los backtests se validan aparte. Si no hay historial de noticias archivado, ejecútalas para empezar una muestra prospectiva.

## Seguridad y datos

- No configures credenciales de broker con acceso a fondos reales. La presencia de claves de Alpaca solo se muestra como configuración; no existe una acción que mande órdenes.
- Nunca compartas `config\.env`; si una clave se expone, revócala en el proveedor.
- yfinance es una biblioteca de terceros. Revisa las condiciones de Yahoo Finance y úsala para investigación personal.
- No es asesoría financiera ni una promesa de resultados.
