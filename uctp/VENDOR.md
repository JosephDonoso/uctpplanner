# Motor `uctp` (copia incluida)

Esta carpeta es una copia del paquete `uctp` del repositorio
[uctp-paper](https://github.com/JosephDonoso/uctp-paper), etiqueta
`paper-2026-11` (commit `ddd7a44`), es decir, el código con el que se
ejecutaron los experimentos del manuscrito. Se omite el subpaquete
`uctp/experiments` (campañas y análisis estadístico), que el planificador no usa.

No modificar estos archivos aquí: los cambios al motor se hacen en
`uctp-paper` y se vuelven a copiar. Las pruebas del motor (resultados
idénticos entre la versión compilada con Numba y la de Python puro, puntos de
control, generador, SSP) están en ese repositorio.

Lo que agrega el planificador vive en `src/`:

- `src/entrada.py`: lectura del JSON del ecosistema (reglas de carga diaria en
  horas/bloques y depuración de registros incompletos).
- `src/salida.py`: exportación al JSON del ecosistema y métricas.
