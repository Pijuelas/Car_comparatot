# AutoScout Inventory 8.0.0

## Nueva estructura del panel
- Navegación con tres áreas: Recopilar, Base de datos y Comparador.
- La vista de recopilación conserva el flujo del scraper alemán existente.
- Se añade un selector visual de mercado. Alemania está activa; España queda identificada como integración pendiente.

## Base de datos avanzada
- Filtros por mercado, portal, texto, marca, modelo, combustible, transmisión, carrocería, vendedor, estado, precio, kilometraje y año.
- Filtros avanzados por potencia, cilindrada, valoración del vendedor, propietarios anteriores, financiación, leasing, venta a particulares, exportación, disponibilidad, color, garantía, historial de accidentes/mantenimiento, equipamiento y condiciones de venta.
- Ordenación y paginación de resultados.
- Migración SQLite no destructiva para incorporar `market_country` a bases de datos existentes.

## Comparador Alemania ↔ España
- Emparejamiento automático por marca, modelo y combustible.
- Selección automática de anuncios por equilibrio precio/kilometraje, menor precio o menor kilometraje.
- Tolerancia configurable de diferencia de año para evitar comparar coches demasiado distintos.
- Filtros independientes de estado declarado para el anuncio alemán y el español.
- Diferencias calculadas de precio y kilometraje, con enlace a cada anuncio.
- Wallapop y Milanuncios aparecen como conectores previstos, no como scrapers ya implementados.

## Compatibilidad
- Se mantiene la CLI y la base de datos compartida en `data/autoscout.db`.
- Los anuncios existentes de `autoscout24.de` se clasifican como mercado `Germany`.
- Los dominios de Wallapop, Milanuncios y portales españoles reconocidos se clasifican como mercado `Spain` al guardar sus anuncios.
