#!/bin/bash
# scripts/update_scrapers.sh
# Reinstalls the vendored usi-scrapers (packages/usi-scrapers) in editable mode
# and verifies the runtime actually imports that copy.
set -e
TRACKER_DIR="/Volumes/Samsam/claude-py/usi-tracker"
SCRAPERS_DIR="$TRACKER_DIR/packages/usi-scrapers"

echo "=== Aktualizacja usi-scrapers (vendored) ==="
[ -d "$SCRAPERS_DIR" ] || { echo "Błąd: $SCRAPERS_DIR nie istnieje."; exit 1; }
[ -f "$TRACKER_DIR/venv/bin/pip" ] || { echo "Błąd: brak venv w $TRACKER_DIR/venv"; exit 1; }

"$TRACKER_DIR/venv/bin/pip" install -e "$SCRAPERS_DIR"

ACTUAL=$(cd "$TRACKER_DIR" && "$TRACKER_DIR/venv/bin/python" -c "import python_worker.config, usi_scrapers; print(usi_scrapers.__file__)")
case "$ACTUAL" in
  "$SCRAPERS_DIR"/*) echo "OK: usi_scrapers -> $ACTUAL" ;;
  *) echo "Błąd: runtime ładuje $ACTUAL zamiast $SCRAPERS_DIR"; exit 1 ;;
esac
echo "=== Aktualizacja zakończona pomyślnie ==="
