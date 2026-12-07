# AutoScout Inventory 8.0.0

Aplicación local para recopilar anuncios de AutoScout24 Alemania, aplicar filtros de marca/precio/kilometraje y guardar el inventario en SQLite.

## Qué incluye

- Scraper Playwright de la versión 6.2.1: aceptación de cookies, pestaña de resultados persistente y extracción de cada anuncio en una pestaña independiente.
- Paginación mediante el botón real `Weiter`, con comprobación del cambio de URL y de que los anuncios de la página realmente han cambiado.
- Panel web en español para seleccionar marcas, precio, kilometraje y páginas máximas.
- Estado de la recopilación, registro de actividad y resumen de anuncios guardados/actualizados/descartados.
- SQLite compartida entre la CLI y el panel web: `data/autoscout.db`.
- Nueva vista de base de datos con filtros multicriterio: mercado, portal, marca, modelo, precio, kilometraje, año, combustible, transmisión, carrocería, vendedor y estado declarado.
- Comparador automático Alemania ↔ España: empareja anuncios por marca, modelo y combustible, permite limitar la diferencia de año y elige candidatos según precio, kilometraje o equilibrio entre ambos.
- Clasificación de mercado por dominio: AutoScout24.de → Germany; Wallapop/Milanuncios y portales `.es` → Spain.
- Estructura preparada para conectar futuros scrapers españoles; Wallapop y Milanuncios aparecen como fuentes pendientes, no como scrapers operativos.
- Se guardan las URL de las imágenes; no se descargan imágenes al equipo.

Los únicos filtros que deciden si se guarda un anuncio son marca, precio y kilometraje. Combustible, transmisión, vendedor, historial, condiciones, equipamiento e imágenes se extraen como datos informativos.

## Instalación en Linux

Desde la carpeta del proyecto:

```bash
python -m venv .venv
source .venv/bin/activate
# En fish:
# source .venv/bin/activate.fish

pip install -r requirements.txt
playwright install chromium
```

Si ya tienes el entorno virtual y Playwright del scraper anterior, instala las dependencias nuevas:

```bash
pip install -r requirements.txt
```

## Iniciar el panel web

```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Abre en el navegador:

`http://127.0.0.1:8000`

Para detener el servidor, pulsa `Ctrl+C` en la terminal.

El panel se sirve localmente en tu equipo. No lo expongas a Internet ni abras el puerto del servidor en el router.

## Uso de la CLI

El scraper de terminal se conserva:

```bash
python main.py search --url "https://www.autoscout24.de/lst/bt_kombi" --max-pages 3
python main.py stats
```

## Base de datos

La base de datos se crea automáticamente en `data/autoscout.db`. El panel y la CLI utilizan el mismo archivo. No borres la carpeta `data` si quieres conservar tu inventario.

## Base de datos y comparador internacional

La tabla `listings` incorpora `market_country`, que se añade automáticamente a las bases de datos antiguas mediante una migración no destructiva. Los anuncios ya existentes de AutoScout24.de se clasifican como `Germany`. Los anuncios de futuros conectores españoles deben conservar el dominio real del portal para que queden clasificados como `Spain` (o asignar explícitamente ese mercado al guardar).

La vista **Base de datos** permite filtrar el inventario completo sin alterar los anuncios almacenados. La vista **Comparador** empareja automáticamente coches con la misma marca, modelo y combustible en ambos mercados, con tolerancia configurable de año y filtros de estado independientes para Alemania y España. El criterio equilibrado puntúa precio y kilometraje; también se puede priorizar solo precio o solo kilometraje.

Los resultados son comparaciones iniciales de precios publicados y kilometraje. No incluyen aún transporte, impuestos, matriculación, garantía ni costes de importación. La calidad del emparejamiento dependerá de que los futuros scrapers normalicen de forma coherente marca, modelo, combustible, año y estado.

## Notas de funcionamiento

- El panel procesa una recopilación cada vez para evitar escrituras concurrentes en SQLite y sesiones simultáneas de navegador.
- El progreso y los registros de actividad se mantienen en memoria mientras el servidor está activo. El inventario guardado permanece en SQLite.
- La lista de marcas disponible se define en `app.py`.
- AutoScout24 puede cambiar su HTML, sus selectores o sus mecanismos de paginación; si eso ocurre, habrá que actualizar el extractor.
