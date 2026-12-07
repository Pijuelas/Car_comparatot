# Versión 6.0.0

- Mantiene la pestaña de resultados abierta durante toda la búsqueda.
- Abre cada anuncio en una pestaña temporal independiente y la cierra al terminar.
- La paginación usa el botón `button.sr-pagination-button--next` / `aria-label="Zu Seite N"`.
- Solo confirma el avance si la URL continúa en `/lst/` y el parámetro `page` coincide con el destino esperado.
- Evita interpretar una ficha de concesionario o un anuncio individual como una página de resultados.
- Conserva la deduplicación por URL canónica y UUID externo de portal.


## Diagnóstico adicional de paginación
- Espera primero la transición de URL con `wait_for_url` (routing SPA).
- Mantiene `wait_for_function` como fallback.
- Si falla, imprime la URL observada y el error real en `[PAGINACION][DIAGNOSTICO]`.


## Versión 6.2.0

- Detecta el popup de consentimiento `#as24-cmp-popup`.
- Acepta todas las cookies mediante el botón oficial `data-testid=as24-cmp-accept-all-button`.
- Espera a que desaparezca el popup antes de extraer anuncios o pulsar `Weiter`.
- Recomprueba el consentimiento en las pestañas de detalle y antes de cada cambio de página.
- Si el popup no puede cerrarse, muestra un diagnóstico explícito en lugar de ocultar el problema.


## 6.2.1-diagnostic
- Añadido desglose de enlaces detectados, anuncios únicos tras canonicalización y anuncios nuevos por página.
- Evita recorrer enlaces duplicados en una misma página y muestra un aviso cuando una página no aporta anuncios nuevos.
- Sin cambios en cookies, extracción, filtros ni almacenamiento.
