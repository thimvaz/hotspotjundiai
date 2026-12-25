"""
utils/data_loader.py
--------------------
Carrega os GeoTIFFs diretamente da pasta local data/.
"""

import os
import numpy as np
import rasterio
import streamlit as st

DATA_DIR = "data"
ANOS     = [2017, 2019, 2021, 2023, 2025]

# Aproximações para converter graus em metros (WGS84)
M_POR_GRAU_LAT = 110_574.0
M_POR_GRAU_LON_EQUADOR = 111_320.0


def _caminho_suhi(ano: int) -> str:
    return os.path.join(DATA_DIR, f"Jundiai_SUHI_{ano}.tif")


def _exigir_arquivo(path: str) -> None:
    if not os.path.exists(path):
        st.error(f"Arquivo não encontrado: {path}")
        st.stop()


def listar_arquivos_disponiveis() -> list[int]:
    """Retorna lista de anos com TIF disponível em data/."""
    return [a for a in ANOS if os.path.exists(_caminho_suhi(a))]


def _validar_georreferenciamento(src, path: str) -> None:
    """
    O mapa (Leaflet) espera limites em graus (EPSG:4326). Se o raster estiver
    em outro sistema (ex.: UTM), o overlay apareceria no lugar errado.
    """
    epsg = src.crs.to_epsg() if src.crs is not None else None
    if epsg is not None and epsg != 4326:
        raise ValueError(
            f"{path}: CRS EPSG:{epsg} não suportado. "
            "Reprojete o raster para EPSG:4326 (lat/lon)."
        )
    b = src.bounds
    if not (-180 <= b.left < b.right <= 180 and -90 <= b.bottom < b.top <= 90):
        raise ValueError(
            f"{path}: limites fora do intervalo de latitude/longitude "
            f"({b.left:.4f}, {b.bottom:.4f}, {b.right:.4f}, {b.top:.4f}). "
            "Verifique o CRS do raster."
        )


@st.cache_data(show_spinner=False)
def carregar_banda(ano: int, banda_num: int):
    """
    Carrega uma banda específica do GeoTIFF de um ano local.

    Bandas:
        1 = LST (°C)
        2 = NDVI
        3 = NDBI
        4 = MNDWI

    Retorna:
        data   : np.ndarray float32 (NaN onde não há dado)
        bounds : rasterio.coords.BoundingBox
        crs    : rasterio.crs.CRS
    """
    path = _caminho_suhi(ano)
    _exigir_arquivo(path)

    with rasterio.open(path) as src:
        _validar_georreferenciamento(src, path)
        if not 1 <= banda_num <= src.count:
            raise ValueError(
                f"{path}: banda {banda_num} inexistente (o arquivo tem {src.count})."
            )
        # masked=True respeita o nodata declarado no GeoTIFF (qualquer valor)
        data = src.read(banda_num, masked=True).astype(np.float32).filled(np.nan)
        bounds = src.bounds
        crs    = src.crs

    # Mascara pixels inválidos para evitar distorções
    if banda_num == 1:  # LST
        data[(data <= 0) | (data > 65)] = np.nan
    else:  # índices espectrais (-1 a +1)
        data[np.abs(data) > 1.5] = np.nan

    return data, bounds, crs


@st.cache_data(show_spinner=False)
def area_pixel_km2(ano: int):
    """
    Área de um pixel em km², calculada a partir da resolução real do raster
    (em graus) e da latitude central — em vez de assumir 30 m × 30 m.

    Retorna (area_km2, largura_m, altura_m).
    """
    path = _caminho_suhi(ano)
    _exigir_arquivo(path)

    with rasterio.open(path) as src:
        res_x, res_y = src.res
        b = src.bounds

    lat_central = np.radians((b.top + b.bottom) / 2.0)
    largura_m = res_x * M_POR_GRAU_LON_EQUADOR * float(np.cos(lat_central))
    altura_m  = res_y * M_POR_GRAU_LAT
    return float(largura_m * altura_m / 1e6), float(largura_m), float(altura_m)


@st.cache_data(show_spinner=False)
def carregar_mapbiomas(ano: int):
    """
    Carrega o TIF de classificação MapBiomas de um ano.
    Não é usado pelo painel atual; mantido para visualizações futuras.
    """
    path = os.path.join(DATA_DIR, f"Jundiai_MapBiomas_{ano}.tif")

    if not os.path.exists(path):
        return None, None, None

    with rasterio.open(path) as src:
        data   = src.read(1).astype(np.float32)
        bounds = src.bounds
        crs    = src.crs

    return data, bounds, crs
