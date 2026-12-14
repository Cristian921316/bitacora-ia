"""Depura la tabla `casas`: borra las casas en las que no vive ningún residente.

Por defecto solo SIMULA (muestra qué borraría). Para borrar de verdad: --aplicar (haz antes ./scripts/respaldo.sh).
En el servidor:  docker compose exec -T app python scripts/depurar_casas.py [--aplicar]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db import casas_sin_residentes, engine, quitar_casas_sin_residentes  # noqa: E402

aplicar = "--aplicar" in sys.argv
with engine.begin() as conn:
    sobran = casas_sin_residentes(conn)
    print(f"Casas sin ningún residente: {len(sobran)}")
    for c in sorted(sobran, key=lambda c: c["casa"].lower()):
        print(f"  - {c['casa']}  ({'al día' if c['al_dia'] else 'impago'})")
    if aplicar:
        borradas = quitar_casas_sin_residentes(conn)
        print(f"BORRADAS: {len(borradas)}")
    else:
        print("Simulación: no se borró nada. Usa --aplicar para borrar.")
