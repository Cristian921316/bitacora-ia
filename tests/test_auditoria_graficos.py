"""Auditoría de las búsquedas de la garita, datos de los pasteles del reporte y pastel de pagos por WhatsApp."""
import io

from openpyxl import load_workbook

import config
import main
from conftest import registrar, texto

ADMIN_TEL = "593991112222"


def buscar(c, mz, villa, exacta=False):
    r = c.get(f"/api/casa/residentes?mz={mz}&villa={villa}" + ("&exacta=1" if exacta else ""))
    assert r.status_code == 200, r.text
    return r.json()


def filas_busquedas(admin):
    return admin.get("/api/reporte?vista=busquedas").json()["filas"]


def sin_ventana(monkeypatch):
    monkeypatch.setattr(main, "VENTANA_BUSQUEDA_SEG", -1)   # cada búsqueda cuenta por separado


# ---------- auditoría de búsquedas ----------
def test_cada_busqueda_de_la_garita_queda_guardada_con_su_resultado(admin, guardia, monkeypatch):
    sin_ventana(monkeypatch)
    registrar(admin, "0988391178", "Mz 6 Villa 23", "Ana")
    registrar(admin, "0977777777", "Mz 7 Villa 1", "Beto")
    registrar(admin, "0966666666", "Mz 7 Villa 10", "Cris")
    registrar(admin, "0955555555", "Mz 8 Villa 2", "Dani")
    admin.post("/api/casas/pago", json={"casa": "Mz 8 Villa 2", "al_dia": False})
    buscar(guardia, "6", "23")        # una
    buscar(guardia, "99", "99")       # no existe
    buscar(guardia, "7", "1")         # 1 coincide exacto
    buscar(guardia, "8", "2")         # casa no al día
    filas = filas_busquedas(admin)
    por_casa = {f["casa"]: f for f in filas}
    assert len(filas) == 4
    assert por_casa["Mz 6 Villa 23"]["resultado"] == "ENCONTRADA" and por_casa["Mz 6 Villa 23"]["casa_encontrada"] == "Mz 6 Villa 23"
    assert por_casa["Mz 99 Villa 99"]["resultado"] == "NO_EXISTE" and por_casa["Mz 99 Villa 99"]["casa_encontrada"] is None
    assert por_casa["Mz 8 Villa 2"]["resultado"] == "NO_AL_DIA"
    assert all(f["usuario"] == "guardia1" for f in filas)
    assert admin.get("/api/reporte?vista=busquedas&estado=NO_EXISTE").json()["total"] == 1


def test_no_se_guardan_nombres_ni_celulares(admin, guardia):
    registrar(admin, "0988391178", "Mz 6 Villa 23", "Persona Secreta")
    buscar(guardia, "6", "23")
    texto_filas = str(filas_busquedas(admin))
    assert "Persona Secreta" not in texto_filas and "988391178" not in texto_filas


def test_busquedas_seguidas_del_mismo_guardia_son_una_sola(admin, guardia):
    registrar(admin, "0988391178", "Mz 6 Villa 23", "Ana")
    buscar(guardia, "6", "2")
    buscar(guardia, "6", "23")       # siguió tecleando: reemplaza a la anterior
    filas = filas_busquedas(admin)
    assert len(filas) == 1 and filas[0]["casa"] == "Mz 6 Villa 23" and filas[0]["resultado"] == "ENCONTRADA"


def test_varias_coincidencias(admin, guardia):
    registrar(admin, "0988391178", "Mz 6 Villa 2", "Ana")
    registrar(admin, "0977777777", "Mz 6 Villa 02", "Beto")
    buscar(guardia, "6", "2")
    f = filas_busquedas(admin)[0]
    assert f["resultado"] in ("VARIAS", "ENCONTRADA")        # según cuántas casas distintas coincidan


def test_solo_el_admin_ve_las_busquedas_y_se_exportan(admin, guardia):
    registrar(admin)
    buscar(guardia, "6", "23")
    assert guardia.get("/api/reporte?vista=busquedas").status_code == 403
    x = admin.get("/api/reporte.xlsx?vista=busquedas")
    filas = list(load_workbook(io.BytesIO(x.content)).active.iter_rows(values_only=True))
    assert filas[0][2] == "Guardia" and filas[1][5] == "ENCONTRADA"


def test_una_falla_al_auditar_no_rompe_la_busqueda(admin, guardia, monkeypatch):
    registrar(admin)
    monkeypatch.setattr(main, "busquedas_garita", None)       # fuerza un error dentro de la auditoría
    assert buscar(guardia, "6", "23")["existe"] is True


# ---------- pasteles del reporte ----------
def test_el_reporte_trae_los_datos_del_pastel_con_todas_las_filas(admin):
    from conftest import registrar as reg
    reg(admin)
    from db import accesos, ahora_iso, engine
    from sqlalchemy import insert
    with engine.begin() as conn:
        for estado, tipo in [("PRE_AUTORIZADO", "VISITA"), ("PRE_AUTORIZADO", "TAXI_UBER"), ("RECHAZADO", "VISITA")]:
            conn.execute(insert(accesos).values(casa="Mz 6 Villa 23", nombre_visitante="X", tipo=tipo, estado=estado,
                                                fecha_hora=ahora_iso(), origen="whatsapp"))
    d = admin.get("/api/reporte?vista=visitas&limite=1").json()
    assert len(d["filas"]) == 1 and d["total"] == 3                      # se muestra 1 pero el pastel cuenta las 3
    por_estado = dict(next(g for g in d["graficos"] if g["campo"] == "estado")["datos"])
    por_tipo = dict(next(g for g in d["graficos"] if g["campo"] == "tipo")["datos"])
    assert por_estado == {"PRE_AUTORIZADO": 2, "RECHAZADO": 1} and por_tipo == {"VISITA": 2, "TAXI_UBER": 1}


def test_el_excel_muestra_autorizado(admin):
    registrar(admin)
    from db import accesos, ahora_iso, engine
    from sqlalchemy import insert
    with engine.begin() as conn:
        conn.execute(insert(accesos).values(casa="Mz 6 Villa 23", nombre_visitante="X", tipo="VISITA",
                                            estado="PRE_AUTORIZADO", fecha_hora=ahora_iso(), origen="whatsapp"))
    x = admin.get("/api/reporte.xlsx?vista=visitas")
    ws = load_workbook(io.BytesIO(x.content)).active
    cab = [c.value for c in ws[1]]
    assert ws[2][cab.index("Estado actual")].value == "AUTORIZADO"
    assert "AUTORIZADO" in admin.get("/api/reporte.csv?vista=visitas").text


# ---------- reporte de pagos por WhatsApp (aparte del reporte de garita) ----------
def test_pide_pagos_solo_con_palabras_de_pagos():
    from resumen import pide_pagos
    for t in ("reporte de pagos", "Resumen de impagos", "reporte de pagos de hoy", "pagos", "informe de morosidad"):
        assert pide_pagos(t), t
    for t in ("reporte de garita", "reporte de hoy", "resumen de la semana", "hoy viene Juan a pagar", "viene Pedro con pagos"):
        assert not pide_pagos(t), t


def poner_casas(admin):
    registrar(admin, "0988391178", "Mz 6 Villa 23", "Ana")
    registrar(admin, "0977777777", "Mz 7 Villa 1", "Beto")
    registrar(admin, "0966666666", "Mz 8 Villa 2", "Cris")
    admin.post("/api/casas/pago", json={"casa": "Mz 8 Villa 2", "al_dia": False})


def test_reporte_de_pagos_manda_solo_el_pastel(admin, wsp, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_TELEFONOS", "0991112222")
    poner_casas(admin)
    r = texto(admin, ADMIN_TEL, "reporte de pagos")
    assert r["resumen"] == "pagos" and wsp == []                           # nada de texto de visitas
    numero, png, pie = wsp.imagenes[-1]
    assert numero == ADMIN_TEL and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert "al día: 2" in pie and "impago: 1" in pie and "66.7" in pie
    assert "Mz 6" not in pie and "Ana" not in pie                          # solo cifras


def test_reporte_de_garita_manda_solo_el_texto_de_visitas(admin, wsp, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_TELEFONOS", "0991112222")
    poner_casas(admin)
    for pedido in ("reporte de garita", "resumen de garita de hoy", "reporte de hoy"):
        r = texto(admin, ADMIN_TEL, pedido)
        assert r["resumen"] == "hoy" and wsp[-1][0] == ADMIN_TEL and "No hay visitas" in wsp[-1][1]
    assert wsp.imagenes == []                                              # sin pastel


def test_un_residente_o_numero_ajeno_no_recibe_el_pastel(admin, wsp):
    registrar(admin, "0988391178", "Mz 6 Villa 23", "Ana")
    texto(admin, "593988391178", "reporte de pagos")        # no es administrador
    assert wsp.imagenes == []


def test_si_falla_la_imagen_llegan_las_cifras_en_texto(admin, wsp, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_TELEFONOS", "0991112222")
    poner_casas(admin)

    async def rota(numero, png, pie):
        raise RuntimeError("Whapi caído")

    monkeypatch.setattr(main, "enviar_imagen_wsp", rota)
    r = texto(admin, ADMIN_TEL, "reporte de pagos")
    assert r["resumen"] == "pagos" and wsp[-1][0] == ADMIN_TEL and "al día: 2" in wsp[-1][1]


def test_pastel_con_todo_al_dia_o_todo_impago():
    import graficos
    assert graficos.pastel_pagos(10, 0)[:4] == b"\x89PNG" and graficos.pastel_pagos(0, 10)[:4] == b"\x89PNG"
