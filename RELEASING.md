# Publicar una versión nueva

1. Cambiar el número en `VERSION` (p. ej. `2.0.1`).
2. Añadir arriba en `CHANGELOG.md` una sección `## 2.0.1` con los cambios (en inglés: es lo que el
   cliente ve en "What's new").
3. Comprobar: `python tests.py`
4. Commit y push a `main`:
   ```
   git commit -am "BankTools 2.0.1"
   git push origin main
   ```
5. Como `VERSION` ha cambiado, GitHub Actions (`.github/workflows/release.yml`) pasa los tests, crea la
   etiqueta `v2.0.1`, el `BankTools_2.0.1.zip` (+ `.sha256`) y publica la Release. La app del cliente la
   ve al abrirse ("Update to 2.0.1").

Si los tests fallan, no se publica nada (se ve en la pestaña Actions del repositorio).
También se puede lanzar a mano: Actions > Release > Run workflow.
