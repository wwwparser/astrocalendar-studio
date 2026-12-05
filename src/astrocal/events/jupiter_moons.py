"""Конфигурации галилеевых спутников: все четыре с одной стороны от Юпитера.

Смещение по прямому восхождению задаёт сторону, а угловое расстояние
до Юпитера определяет, отделился ли весь спутник от видимого диска.
Момент для календаря выбираем внутри окна наблюдаемости из Москвы
(Юпитер выше 10°, Солнце ниже −6°).
"""
from __future__ import annotations

import datetime as dt

import numpy as np

from ..core import (Event, body, constellation_at, earth, jupiter_moons, observer,
                    find_zero, timescale, to_msk, ts_range)
from ..fmt import magnitude, ru_constellation

MOONS = {"io": 501, "europa": 502, "ganymede": 503, "callisto": 504}
MOON_RU = {"io": "Ио", "europa": "Европа", "ganymede": "Ганимед", "callisto": "Каллисто"}
MOON_RADIUS_KM = {"io": 1821.6, "europa": 1560.8,
                  "ganymede": 2631.2, "callisto": 2410.3}
JUPITER_EQUATORIAL_RADIUS_KM = 71492.0
JUPITER_POLAR_RADIUS_KM = 66854.0
SUN_RADIUS_KM = 695700.0


def satellite(code: int):
    """Вектор от барицентра Солнечной системы к спутнику или центру планеты."""
    from ..core import planets
    for seg in jupiter_moons().segments:
        if seg.target == code and seg.center == 5:
            return planets()["jupiter barycenter"] + seg
    raise KeyError(f"в jup380s нет сегмента 5->{code}")


def _apparent_geometry(grid):
    """Смещения к востоку и запас до ухода за лимб или в полную тень."""
    site = earth().at(grid)
    jup = site.observe(satellite(599)).apparent()
    j_ra, j_dec, _ = jup.radec()
    # Экваториальный радиус даёт консервативную границу видимого лимба.
    radius = np.arcsin(JUPITER_EQUATORIAL_RADIUS_KM / jup.distance().km)
    offsets, gaps = {}, {}
    for name, code in MOONS.items():
        astrometric = site.observe(satellite(code))
        pos = astrometric.apparent()
        s_ra, s_dec, _ = pos.radec()
        d_ra = (s_ra.degrees - j_ra.degrees + 180.0) % 360.0 - 180.0
        offsets[name] = d_ra * np.cos(np.radians(j_dec.degrees)) * 3600.0
        distance = pos.distance().km
        moon_radius = np.arcsin(MOON_RADIUS_KM[name] / distance)
        limb_gap = pos.separation_from(jup).radians - radius - moon_radius
        emission = timescale().tdb_jd(grid.tdb - astrometric.light_time)
        shadow_gap = _shadow_clearance(emission, name) / distance
        gaps[name] = np.degrees(np.minimum(limb_gap, shadow_gap)) * 3600.0
    return offsets, gaps


def _side_margin(offsets, gaps, direction):
    return np.minimum(
        np.min([direction * offsets[moon] for moon in MOONS], axis=0),
        np.min(list(gaps.values()), axis=0),
    )


def fully_in_jupiter_shadow(emission, moon: str):
    """Весь ли диск спутника в умбре в момент события у Юпитера."""
    return _shadow_clearance(emission, moon) < 0


def _shadow_clearance(emission, moon: str):
    center = satellite(599).at(emission).position.km
    moon_offset = satellite(MOONS[moon]).at(emission).position.km - center
    anti_sun = center - body("sun").at(emission).position.km
    sun_distance = np.linalg.norm(anti_sun, axis=0)
    direction = anti_sun / sun_distance
    depth = np.sum(moon_offset * direction, axis=0)
    offset = np.linalg.norm(moon_offset - direction * depth, axis=0)
    # Полярный радиус даёт нижнюю оценку размера полной тени.
    umbra = JUPITER_POLAR_RADIUS_KM - depth * (
        SUN_RADIUS_KM - JUPITER_POLAR_RADIUS_KM) / sun_distance
    return np.maximum(-depth, offset + MOON_RADIUS_KM[moon] - umbra)


def _observable_mask(grid):
    site = observer()
    jup_alt = site.at(grid).observe(body("jupiter")).apparent().altaz()[0].degrees
    sun_alt = site.at(grid).observe(body("sun")).apparent().altaz()[0].degrees
    return (jup_alt > 10.0) & (sun_alt < -6.0)


def all_events(start: dt.datetime, end: dt.datetime,
               step_minutes: int = 10) -> list[Event]:
    from ..magnitudes import planet_magnitude

    grid = ts_range(start, end, step_minutes)
    offsets, gaps = _apparent_geometry(grid)
    visible = _observable_mask(grid)

    out: list[Event] = []
    ts = timescale()
    for side, direction in (("восточнее", 1), ("западнее", -1)):
        mask = _side_margin(offsets, gaps, direction) > 0

        def margin(tt):
            return _side_margin(*_apparent_geometry(ts.tt_jd(tt)), direction)

        i = 0
        n = len(mask)
        while i < n:
            if not mask[i]:
                i += 1
                continue
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            window = np.arange(i, j + 1)
            good = window[visible[window]]
            if len(good):
                k = int(good[0])   # начало окна наблюдаемости конфигурации
                start_tt = float(grid[k].tt)
                if k == i and k > 0 and visible[k - 1]:
                    start_tt = find_zero(margin, float(grid[k - 1].tt), start_tt,
                                         iterations=24)
                when = to_msk(ts.tt_jd(start_tt))
                # В календаре указываем первую целую минуту после контакта.
                if when.second or when.microsecond:
                    when = when.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
                t = ts.from_datetime(when)
                if t.tt > grid[-1].tt or margin(t.tt) <= 0 or not _observable_mask(t):
                    i = j + 1
                    continue
                const = ru_constellation(constellation_at()(
                    earth().at(t).observe(body("jupiter")).apparent()))
                at_start, _ = _apparent_geometry(t)
                sep = ", ".join(
                    f"{MOON_RU[m]} {at_start[m]:+.0f}″" for m in MOONS)
                out.append(Event(
                    when=when,
                    text=(f"Все четыре галилеевых спутника видны {side} Юпитера "
                          f"({magnitude(planet_magnitude('jupiter', t))})"),
                    category="jupiter_moons",
                    computed=(f"на {when:%d.%m %H:%M} МСК все четыре спутника "
                              f"целиком вне диска Юпитера и видны из Москвы; смещения: {sep}"),
                    sources=["Skyfield + JPL jup380s"],
                    precision="minute",
                    notes=f"созвездие {const}",
                ))
            i = j + 1
    return out
