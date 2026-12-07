# Pendientes — Simulador Clínica Salud Integral (Grupo 7)

Marca con `[x]` lo que se vaya cerrando.

## Fase A — Base y validación ✅
- [x] 1. Entorno virtual (`IN/App/.venv`) + `requirements.txt` + prueba de ttkbootstrap con Tk 9
- [x] 2. Ruta relativa en `validacion.py` y mensaje de error con el nombre correcto
- [x] 3. Regenerar `Datos Excel.json` desde `SimulacionYASAI2.0.xlsx` (38 pacientes)
- [x] 4. `validar_todo()`: Prueba 1 = 100 %, Prueba 2 = 12 de 12 comparables
- [x] 5. `sin_iniciar_al_cierre` en `CLAVES_RESUMEN` y en la comparación con YASAI
- [x] 6. Docstring de la app y bug de `necesita_datos` en `_correr`

## Fase B — App con CustomTkinter (estilo macOS)
> Se cambió de ttkbootstrap a CustomTkinter: el diseño cuadrado se veía tosco.
- [x] 7. Esqueleto: barra lateral, barra superior (chips + médicos/ventanillas − +),
      modal "Parámetros…", páginas Inicio y Una jornada (tarjetas + tabla), pie con progreso
- [x] 8. Ejecución en hilo + barra de progreso (que no se congele)

## Fase C — Simulación en vivo (adelantada: es la pantalla principal) ✅
- [x] 17. Plano de la clínica en Canvas (`vivo.py`) con paneles de vidrio esmerilado (Pillow)
- [x] 18. Reproducir la jornada SimPy con play / pausa / reiniciar / velocidad x1–x30
- [x] 19. Panel en vivo (reloj, colas, atendidos, pendientes, espera, utilización, cola máx.)
      + médicos/ventanillas − + y "Otra jornada" (semilla + 1). Al final coincide con calcular_indicadores()
- [x] 19b. Vista isométrica 2.5D: piso, paredes, mostrador, sillas, consultorios; personas que
      caminan y se sientan (color de ropa = estado); pantalla completa (sin barra lateral ni superior)
- [ ] 19c. Revisar con el usuario: aspecto de las personas, velocidad, tamaños
- [x] 19d. Clínica más realista: paredes con grosor, ventanas, parquet, consultorios amueblados,
      plantas y sombras suaves (3D con Ursina probado y descartado)
- [x] 19e. Dashboard en vivo a la derecha (estilo FlexSim): KPIs, llegados/atendidos, donas por
      médico, colas y tabla por médico; se oculta con "Ocultar ›"
- [x] 19f. Sillas reales (sala, consultorio, oficina), personas más grandes con brazos y cabello,
      piernas y brazos que se mueven al caminar, info del paciente al pasar el mouse
- [x] 19g. Observaciones del usuario: admisión en la esquina del fondo con sillas de espera;
      sala mirando a los consultorios; rutas por puertas y pasillos (verificado: nadie cruza
      paredes ni mostrador); cada paciente conserva su silla; minutos de espera sobre la cabeza
- [x] 19h. Fila en zigzag (serpiente con postes y cinta) en admisión, en lugar de las sillas azules;
      kiosko de turnos; tabique del consultorio 1 restaurado; tótem "TURNOS" en la sala y
      pantallitas sobre cada puerta con el número del paciente en consulta (parpadean al llamar);
      personas con ojos y sombreado; el médico escribe y la recepcionista teclea cuando atienden
- [x] 19i. La clínica crece con los recursos (consultorio ≥ 4,6 y 1,7 de mostrador por ventanilla);
      pantallas: marco de puerta con pantalla en cada consultorio + muro con TV "TURNOS" en la sala
- [x] 19k. Pantallas con el texto dibujado en la cara inclinada (no se sale del borde); en cada
      consultorio el escritorio queda a la izquierda, lejos del tabique (ya no atraviesa la pared)
- [x] 19l. Letrero luminoso "Clínica Salud Integral" en la pared izquierda; "Admisión" en la pared del fondo
- [x] 19m. Dashboard en vivo responsive: ancho según la ventana, KPIs 2x2, leyendas sobre el gráfico,
      columnas de la tabla repartidas; cambio entre paneles inmediato (escena en caché, sin saltos)
- [x] 19n. Donas = utilización (igual que el modelo al cierre) + estado actual aparte; tabla
      "Rendimiento por médico" con pastilla de estado y barra de utilización
- [x] 19o. Cambio En vivo ↔ Dashboard fluido (2,2 s → 0,05 s): la vista en vivo se superpone con place(),
      solo la página visible queda montada y los gráficos se redibujan una vez al terminar de redimensionar
- [x] 19p. Dashboard entendible: pestañas Análisis / Tabla de pacientes, 8 indicadores en una fila,
      "Lectura de la jornada" (demanda, cuello de botella, riesgo, cierre), cada gráfico con pregunta,
      cómo leerlo y conclusión automática (analisis.py); eje X en horas del día
- [x] 19q. Dashboard simplificado para el gerente: veredicto en una línea, 4 números (atendidos, espera
      por médico, médicos ocupados, tiempo ocioso), agenda por recurso (gráfico 3: periodos de atención
      y % por médico y recepción), colas cada 15 min y espera por etapa; explicaciones solo con ⓘ
- [x] 19r. "Tiempo libre" de médicos y recepción; franja "más pacientes esperando"; hover con el valor
      en los 3 gráficos (paciente y horario de cada bloque, tramos libres, cola por tramo, espera máxima)
- [x] 19s. Detalles del resumen: logo e íconos dibujados (iguales en Mac y Windows), botón activo relleno,
      sin "Grupo 7"; chips con nombre claro y globo explicativo; título "Resumen de la jornada";
      selector gris con opción blanca; agenda con bloques redondeados y % en píldora; globo oscuro;
      gráficos que se construyen al entrar (~0,65 s); el pie muestra solo el mensaje de la sección
- [x] 19t. Animación bloque por bloque con blitting (~2 ms por cuadro, antes ~40); globo claro y compacto;
      cambio de módulo 60–125 ms → ~40 ms (sin cambiar la fuente de los botones, sin redibujar si el
      tamaño no cambió); tabla de pacientes en horas, con médico, filtro por estado y filas alternadas
- [x] 19u. Revisión de analista: cola máxima y tiempo en sistema visibles; aviso de día cargado/tranquilo
      en el veredicto; chip de ocupación teórica sin verde; "N esperaron más de 20 min"; pendientes =
      "terminaron después de las 16:00"; % enteros y plurales; el globo se oculta solo al salir el mouse
- [x] 19v. Franja con los demás indicadores del enunciado (recibidos, espera en recepción, tiempo en la
      clínica, cola máxima, pendientes/sin iniciar) con globo explicativo; hover de colas en personas
      enteras; selector y Exportar en la línea del título para dar más alto a los gráficos
- [x] 19w. Monte Carlo como el resumen: veredicto ("1 de cada 13 días se pasa de 20 min"), 4 tarjetas con ⓘ,
      pestañas Análisis / Estadísticas, histograma con franja "9 de cada 10 días", promedio, meta,
      días extremos resumidos, hover por barra y barras que suben; tabla sin datos sin sentido en las
      probabilidades
- [x] 19w2. Botón «Otra muestra» en Monte Carlo: las N semillas siguientes y comparación con la muestra
      anterior en el pie; «Correr» vuelve a la muestra oficial (reproducible)
- [x] 19w3. Clic en una barra del histograma: abre el día «del medio» de esa barra en vivo y en el resumen
      (la réplica i usa la semilla base + i); manito al pasar el mouse
- [ ] 19x. Escenarios y Validación con el mismo estilo (veredicto, hover, animación, menos jerga)
- [ ] 19y. Primera visita a Escenarios/Validación: ~0,5–1 s bloqueado al dibujar (constrained_layout de 4
      paneles + scrollbar); revisar al rediseñar esos módulos
- [ ] 19j. (Opcional) Zoom con la rueda del mouse y arrastrar para mover la vista (útil con 6+ médicos)

## Fase B (continuación) — Dashboard y análisis
- [x] 9. Dashboard · Gráfico 1: evolución de las colas en el tiempo
- [x] 10. Dashboard · Gráfico 2: espera por etapa (admisión vs consulta)
- [x] 11. Dashboard · Gráfico 3: utilización de recursos
- [x] 12. Monte Carlo · Gráfico 4: histograma (línea del umbral, P5/P95) + tabla de estadísticas
      (selector de indicador, 4 tarjetas, corre en un hilo; 1000 jornadas en ~0,3 s)
- [x] 13. Escenarios · Gráfico 5: comparación de los 3 escenarios + tabla (mismas semillas;
      tarjetas por escenario, Δ contra el actual con IC 95 % y significancia, lectura automática)
- [x] 15. Botón Exportar CSV: jornada (pacientes + indicadores), Monte Carlo (réplicas + resumen),
      Escenarios (medias + Δ con IC 95 %) y Validación
- [x] 16. Sección "Validación": veredicto por prueba, tabla Prueba 1 (38/38, 11/11 iguales),
      gráfico z por indicador y tabla Prueba 2 (12 de 12 comparables) + Exportar CSV

## Mejoras de la revisión contra el enunciado
- [ ] 25. Comentarios didácticos en `modelo.py` (env, env.now, env.process, yield, env.timeout, Resource)
      sin tocar la lógica: guion para "explicación del código" (2 pts)
- [ ] 26. Limpieza antes de entregar: `Datos Excel (viejo).json`, `__pycache__`, ¿`app_simple.py`?

## Fase D — Entrega
- [ ] 20. Prueba en Thonny y en otra PC (sin rutas absolutas)
- [ ] 21. (Opcional) `.exe` con PyInstaller (generarlo en Windows)
- [ ] 22. (Opcional) Escenario "consulta más corta" en el Excel
- [ ] 23. Informe técnico: comparación Excel/Python, Monte Carlo, recomendación
- [ ] 24. Capturas y guion para la exposición de 20 min

---

## Checklist de prueba de la app (repetir al terminar la Fase B)

1. [ ] **Una jornada**: cambiar Médicos a 3 y comparar los indicadores con 2 médicos.
2. [ ] **Monte Carlo**: correr con 1000 y con 5000 jornadas. ¿La ventana se congela?
3. [ ] **Escenarios**: ¿la comparación se entiende de un vistazo?
4. [ ] **Validar vs Excel**: Prueba 1 = 100 % y Prueba 2 comparable.
5. [ ] **Aspecto general**: ¿alguien que no conoce el proyecto entiende qué hacer?
      (El profe advierte: no debe ser un programa que solo muestre texto.)

### Observaciones de la primera prueba (versión simple, 2026-12-06)
- No se entiende qué hacer: todo es texto plano en una caja, sin guía ni gráficos.
- Los botones están lejos de los resultados; no queda claro qué parámetros usa cada uno.
