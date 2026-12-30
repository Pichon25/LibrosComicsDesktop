# Diseño

Los colores, tamaños y estilos están en `ui/styles/theme.py`. Las pantallas no definen colores propios.

- **Identidad**: biblioteca clásica. Verde botella como color principal, latón como secundario y títulos con serifa
  (Sitka o Georgia). La navegación es una banda oscura de 98 px con las diez secciones, en los dos temas.
- **Temas**: el claro y el oscuro se diseñan por separado y se cambian al instante.
- **Un solo panel lateral** a la derecha para la ficha, los filtros y los ajustes, en lugar de ventanas apiladas.
- **Portadas**: la obra que no tiene recibe una tipográfica generada, estable por título.

`tools/ui_audit.py CARPETA --themes=dark,light --sizes=1366x768` recorre 36 pantallas con una biblioteca inventada,
guarda capturas y comprueba textos cortados, solapamientos y contraste (WCAG 2.1 AA).
