# TANK PRO: pruebas con la pedalera real

Cosas que solo se pueden comprobar con la pedalera conectada y la guitarra (las pruebas
automáticas usan una pedalera simulada). Marca cada una al hacerla y avisa si algo sale distinto.

## Dónde probar (lugares que ninguno de tus presets usa)

| Para | Lugar | Nota |
|---|---|---|
| Probar sonido y guardar | **Preset 30D** | Ábrelo en "Mis presets" antes de empezar |
| NAM | **AMP #89** | Tiene tu SVT-GAIN4: sirve para la prueba 1 (ver abajo) |
| NAM, segundo número | **AMP #83** | Para confirmar que la app guarda en el número correcto |
| IR | **CAB #58** | Lugar de pruebas principal (#57 también está libre) |

Revisado el 2026-12-08 leyendo los 120 presets. Si luego usas alguno de estos lugares en un
preset tuyo, elige otro que ningún preset use. **Ojo:** "sin usar" no quiere decir vacío: el
#77 (FLOYD-STUDIO) y el #89 (SVT-GAIN4) tienen capturas tuyas. Los de fábrica sin usar son #71,
#72, #73, #81 y #82.

**Ojo:** cargar un IR o un NAM reemplaza para siempre el modelo de fábrica de ese lugar. La app no
lo puede leer de vuelta, así que prueba solo en los lugares de la tabla.

## Antes de empezar

1. Conecta la pedalera por USB a la PC.
2. Cierra Velody: agarra el puerto MIDI de la pedalera y la app no la ve.
3. Abre la app "TANK PRO" desde el menú.
4. En "Mis presets", carga el **30D**.

## Lista

### NAM (ampli)

- [ ] **1. NAM cargado por la app, AMP #89 (con el bajo).** El 2026-12-08 la app volvió a cargar
  tu SVT-GAIN4 desde TONE3000 en el #89 (ahí estuvo un rato el SD-1 de prueba). Falta escucharlo.
  - Haz esto: carga el 2A, cambia el AMP al #89 (SVT-GAIN4) y toca; luego al #90 (SVT-GAIN5, el
    del preset). No guardes; "Descartar cambios" lo deja como estaba.
  - Debe pasar: el #89 suena un poco más limpio que el #90, con el mismo volumen más o menos.
  - Avísame si hay silencio, ruido, un volumen muy distinto o un sonido roto.
- [ ] **2. NAM en otro número, AMP #83.**
  - Haz esto: bloque AMP → "Cargar NAM", elige `Descargas/Boss SD-1 L-10 T-5 D-0 TTSV10.nam`,
    ponle de nombre **"SD-1 en 83"** y cárgalo en **#83**.
  - Debe pasar: el AMP #83 se llama "SD-1 en 83", suena igual que el #89, y el #89 no cambia.
  - Esta prueba confirma la numeración; hasta ahora solo se confirmó el #89.
- [ ] **3. NAM desde TONE3000.**
  - Haz esto: bloque AMP → "Buscar NAM en TONE3000", elige un tono y vuelve a la app. Los
    archivos A1 deben verse grises, sin poder elegirlos. Carga uno A2 en el **#89**.
  - Debe pasar: el AMP #89 toma el nombre del archivo y suena.

### IR (gabinete)

- [x] **4. IR desde archivo, CAB #58.** Hecho el 2026-12-08: la pedalera mostró "desde la PC".
- [x] **5. IR desde TONE3000, CAB #58.** Hecho el 2026-12-08: "TF ORANGE 4X1".

### Presets y pantalla

- [x] **6. Guardar y renombrar en 30D.** Hecho el 2026-12-08: se renombró y se regresó al nombre
  original.
- [x] **7. Perillas, switches y modelos en vivo.** Hecho el 2026-12-08.
- [ ] **8. La cadena de efectos se acomoda.**
  - Haz esto: haz la ventana de la app angosta.
  - Debe pasar: los bloques bajan a dos filas, sin barra de desplazamiento.
- [x] **9. Reordenar la cadena.** Hecho el 2026-12-08: los bloques cambian de posición desde la
  app (arrastrando y con ◀ ▶).
- [ ] **11. Arrastrar presets.** (Intercambiar con ⇄ ya funcionó el 2026-12-08.)
  - Haz esto: en "Mis presets", arrastra el 30D sobre el 30C y luego toca **Deshacer** en el aviso.
    Después arrastra con **Ctrl** presionado (copia) y otra vez **Deshacer**.
  - Debe pasar: el 30C y el 30D cambian de lugar, y con Deshacer vuelven a como estaban. La copia
    reemplaza el destino, y Deshacer lo regresa. Ningún otro preset cambia.

- [ ] **12. Exportar e importar.**
  - Haz esto: en "Mis presets", toca **Exportar todos** (tarda unos 12 s) y guarda el archivo. Luego
    **Importar…**, elige ese archivo, busca el 30C en la lista, ponle destino **30D** e
    "Importar en 30D" (dos clics). Después toca **Deshacer** en el aviso.
  - Debe pasar: se descarga un `tankpro-presets-….json`; el 30D queda igual al 30C y con Deshacer
    regresa a como estaba. Ningún otro preset cambia.

- [ ] **13. Renombrar sin cargar.**
  - Haz esto: en "Mis presets", con otro preset cargado, toca **✎** en el 30D, escribe "PRUEBA 13"
    y Enter. Revisa la pantalla de la pedalera al cargar el 30D. Luego **Deshacer**.
  - Debe pasar: el 30D se llama "PRUEBA 13" (y suena igual que antes); con Deshacer vuelve a su
    nombre. El preset que estaba sonando no cambia.

- [ ] **14. Buscar en TONE3000 desde la app.**
  - Haz esto: bloque AMP → escribe "tube screamer" en el buscador, elige "Pedales" y **Buscar**.
    Toca un resultado, elige un archivo y cárgalo en el **#89**.
  - Debe pasar: salen tonos con NAM A2 (con foto, autor y descargas); "Más resultados" trae más;
    el tono elegido abre su lista de archivos y se carga como en la prueba 3.

### Actualización automática (después de publicar la versión 0.8.0)

- [ ] **10. Actualizar desde la app.**
  - Haz esto: cuando salga una versión nueva en GitHub, abre la app.
  - Debe pasar: aparece el aviso "Actualizar". Le das clic y la app se reinicia sola con la
    versión nueva.

## Al terminar con las capturas del celular

- Apaga en el celular "Enable Bluetooth HCI snoop log" (Opciones de desarrollador → Disabled).
