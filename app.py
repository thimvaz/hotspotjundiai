"""
Ilhas de Calor Urbanas — Jundiaí/SP
Painel interativo para planejamento urbano
"""

import streamlit as st
import numpy as np
from streamlit_folium import st_folium
from utils.data_loader import carregar_banda, listar_arquivos_disponiveis, area_pixel_km2
from utils.raster_utils import (
    calcular_hotspots,
    calcular_persistencia,
    estatisticas_hotspot,
    limiar_cronico,
)
from utils.map_builder import criar_mapa_base, construir_camadas

st.set_page_config(
    page_title="Ilhas de Calor — Jundiaí/SP",
    page_icon="🌡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# CSS mínimo para ajuste visual
st.markdown("""
<style>
    header { background-color: transparent !important; }
    .block-container { padding-top: 2rem; }
    .stMetric label { font-size: 0.85rem; }
    h1 { font-size: 1.4rem !important; }
</style>
""", unsafe_allow_html=True)

# ── Constantes ────────────────────────────────────────────────────────────────
BANDAS = {"LST (°C)": 1, "NDVI": 2, "NDBI": 3, "MNDWI": 4}
CENTRO = [-23.19, -46.89]
ZOOM   = 12

# Limiar de NDVI onde o SHAP muda de comportamento (TCC: inflexão em 0,65–0,70)
NDVI_LIMIAR_PADRAO = 0.65

# ── Helpers ───────────────────────────────────────────────────────────────────
def _banda(ano: int, banda_num: int):
    """carregar_banda com erro amigável para raster inválido (CRS, banda, etc.)."""
    try:
        return carregar_banda(ano, banda_num)
    except ValueError as e:
        st.error(f"⚠️ {e}")
        st.stop()

@st.cache_data(show_spinner=False)
def obter_persistencia_cacheada(anos_tupla: tuple):
    mascaras = []
    bounds = None
    for a in anos_tupla:
        lst_a, bounds, _ = carregar_banda(a, 1)
        mascaras.append(calcular_hotspots(lst_a, manter_nan=True))
    return calcular_persistencia(mascaras, bounds)

def _persistencia(anos):
    try:
        return obter_persistencia_cacheada(tuple(sorted(anos)))
    except ValueError as e:
        st.error(f"⚠️ {e}")
        st.stop()

def _cmap_para_banda(banda_num: int) -> str:
    return {1: "RdYlBu_r", 2: "RdYlGn", 3: "RdYlBu_r", 4: "Blues"}.get(banda_num, "viridis")

def _barra_gradiente_html(cmap_nome: str, vmin: float, vmax: float, label: str) -> str:
    """Renderiza uma barra de cores contínua leve e limpa abaixo do mapa."""
    grad = {
        "RdYlBu_r": "linear-gradient(to right, #313695, #74add1, #ffffbf, #f46d43, #a50026)",
        "RdYlGn":   "linear-gradient(to right, #a50026, #f46d43, #ffffbf, #66bd63, #006837)",
        "Blues":    "linear-gradient(to right, #f7fbff, #6baed6, #08306b)",
    }.get(cmap_nome, "linear-gradient(to right, #440154, #21918c, #fde725)")
    return f"""
    <div style="margin: 6px 0 14px 0; font-size: 0.85rem;">
        <strong>{label}</strong>
        <div style="background: {grad}; height: 14px; border-radius: 4px; border: 1px solid #ccc; margin: 4px 0;"></div>
        <div style="display: flex; justify-content: space-between; color: #555;">
            <span>{vmin:.2f}</span>
            <span>{(vmin + vmax) / 2:.2f}</span>
            <span>{vmax:.2f}</span>
        </div>
    </div>
    """

def _texto_interpretacao(camada: str):
    textos = {
        "LST (°C)": "Temperatura de superfície em graus Celsius. "
                    "Vermelho = mais quente, azul = mais frio. "
                    "Hotspots (overlay vermelho) = pixels acima de μ + 2σ do município, "
                    "calculados separadamente para cada ano.",
        "NDVI":     "Índice de vegetação (−1 a +1). Verde = vegetação densa, vermelho = "
                    "solo exposto ou área construída. NDVI > 0.4 indica vegetação saudável.",
        "NDBI":     "Índice de área construída (−1 a +1). Vermelho = alta densidade "
                    "de superfícies impermeáveis (concreto/asfalto), azul = vegetação.",
        "MNDWI":    "Índice de água modificado (−1 a +1). Azul escuro = água. "
                    "Identifica rios, represas e áreas alagadas.",
    }
    st.markdown(textos.get(camada, ""))

def _legenda_persistencia(n_anos: int) -> str:
    cores = ["#f4f4f5", "#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"]
    rotulos = (
        ["Nunca hotspot"]
        + [f"{k} ano" if k == 1 else f"{k} anos" for k in range(1, n_anos)]
        + [f"{n_anos} anos (todos)"]
    )
    itens = ""
    for c, r in zip(cores, rotulos):
        itens += (f'<span style="background:{c};display:inline-block;'
                  f'width:18px;height:18px;border-radius:3px;'
                  f'margin-right:6px;vertical-align:middle; border: 1px solid #ccc;"></span>{r}&nbsp;&nbsp;')
    return f"<div style='padding:8px 0'>{itens}</div>"

def _texto_classes_persistencia(n_anos: int) -> str:
    """Mesmas classes usadas na página de Zonas Prioritárias."""
    lim = limiar_cronico(n_anos)
    linhas = [
        "**0** — Nunca foi hotspot no período analisado",
        "**1** — Hotspot transitório (emergente, expansão urbana recente)",
    ]
    if lim > 2:
        faixa = "2" if lim == 3 else f"2–{lim - 1}"
        linhas.append(f"**{faixa}** — Hotspot intermitente")
    faixa_c = f"{lim}" if lim == n_anos else f"{lim}–{n_anos}"
    linhas.append(f"**{faixa_c}** — Hotspot crônico estrutural (intervenção prioritária)")
    return "  \n".join(linhas)

# ── Cabeçalho e Validação de Dados ────────────────────────────────────────────
anos_ok = listar_arquivos_disponiveis()
if not anos_ok:
    st.error("⚠️ Nenhum arquivo de dados encontrado na pasta `data/`. "
             "Consulte o README para instruções de download.")
    st.stop()

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.image("https://upload.wikimedia.org/wikipedia/commons/thumb/0/09/"
             "Flag_of_Jundiaí.svg/200px-Flag_of_Jundiaí.svg.png", width=80)
    st.title("Ilhas de Calor\nJundiaí/SP")
    st.caption(f"Landsat 8 · {min(anos_ok)}–{max(anos_ok)}")
    st.divider()

    pagina = st.radio(
        "Visualização",
        ["🌡️ Temperatura e Hotspots",
         "📍 Persistência de Hotspots",
         "🎯 Zonas Prioritárias"],
        label_visibility="collapsed"
    )
    st.divider()

    if pagina == "🌡️ Temperatura e Hotspots":
        ano = st.select_slider("Ano", options=anos_ok, value=max(anos_ok)) \
            if len(anos_ok) > 1 else anos_ok[0]
        camada = st.selectbox("Índice base", list(BANDAS.keys()))
        mostrar_hotspots = st.toggle("Sobrepor hotspots (LST > μ + 2σ)", value=True)
        opacidade = st.slider("Opacidade do raster", 0.1, 1.0, 0.75, 0.05)

    elif pagina == "📍 Persistência de Hotspots":
        anos_sel = st.multiselect(
            "Anos incluídos no cálculo",
            anos_ok, default=anos_ok,
            help="Selecione quais anos compõem o mapa de persistência"
        )
        opacidade = st.slider("Opacidade", 0.1, 1.0, 0.80, 0.05)

    elif pagina == "🎯 Zonas Prioritárias":
        st.info("Mapa gerencial de suporte à decisão para direcionamento de políticas públicas.")
        opacidade = st.slider("Opacidade", 0.1, 1.0, 0.85, 0.05)

    st.divider()
    basemap = st.selectbox(
        "Mapa base",
        ["OpenStreetMap", "CartoDB Positron", "Esri Satellite"],
    )

# Mapa base único (só muda se o usuário trocar o provedor de tiles)
mapa_base = criar_mapa_base(CENTRO, ZOOM, basemap)

# ── Página: Temperatura e Hotspots ────────────────────────────────────────────
if pagina == "🌡️ Temperatura e Hotspots":
    st.subheader(f"🌡️ {camada} — Jundiaí/SP · {ano}")

    with st.spinner("Carregando dados..."):
        banda_num = BANDAS[camada]
        dados, bounds, _ = _banda(ano, banda_num)
        lst, _, _        = _banda(ano, 1)

    estat = estatisticas_hotspot(lst)
    if estat is None:
        st.warning("Não há pixels válidos de LST neste ano.")
        st.stop()

    media, desvio, limiar = estat
    lst_valido = lst[np.isfinite(lst)]
    n_hot   = int(np.sum(lst_valido > limiar))
    pct_hot = 100 * n_hot / lst_valido.size

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("LST Média", f"{media:.1f} °C")
    c2.metric("LST Máxima", f"{float(lst_valido.max()):.1f} °C")
    c3.metric("Limiar hotspot", f"{limiar:.1f} °C")
    c4.metric("Área de hotspot", f"{pct_hot:.1f}%")

    hotspot_mask = calcular_hotspots(lst) if mostrar_hotspots else None
    cmap_atual = _cmap_para_banda(banda_num)

    fg, vmin_calc, vmax_calc = construir_camadas(
        raster       = dados,
        bounds       = bounds,
        camada_nome  = f"{camada} · {ano}",
        cmap         = cmap_atual,
        opacidade    = opacidade,
        hotspot_mask = hotspot_mask,
    )

    st_folium(
        mapa_base,
        feature_group_to_add=fg,
        height=560,
        use_container_width=True,
        key="mapa_jundiai",
        returned_objects=[],  # Zero recarregamentos ao dar zoom ou arrastar!
    )

    st.markdown(_barra_gradiente_html(cmap_atual, vmin_calc, vmax_calc, f"{camada} ({ano})"), unsafe_allow_html=True)

    with st.expander("ℹ️ Como interpretar"):
        _texto_interpretacao(camada)

# ── Página: Persistência ──────────────────────────────────────────────────────
elif pagina == "📍 Persistência de Hotspots":
    if len(anos_sel) < 2:
        st.subheader("📍 Persistência Espacial de Hotspots")
        st.warning("Selecione pelo menos 2 anos para calcular persistência.")
        st.stop()

    st.subheader(f"📍 Persistência Espacial de Hotspots · {min(anos_sel)}–{max(anos_sel)}")

    with st.spinner("Calculando persistência..."):
        persistencia, bounds_ref = _persistencia(anos_sel)

    pixel_km2, larg_m, alt_m = area_pixel_km2(max(anos_ok))
    n_anos = len(anos_sel)
    lim = limiar_cronico(n_anos)

    scores_unicos = sorted({lim, n_anos})
    cols = st.columns(len(scores_unicos) + 1)
    cols[0].metric("Anos analisados", n_anos)
    for idx, score in enumerate(scores_unicos):
        n_pixels = int(np.sum(persistencia >= score))
        label = f"≥ {score} anos" if score < n_anos else f"Todos os anos ({n_anos})"
        cols[idx + 1].metric(label, f"{n_pixels * pixel_km2:.1f} km²")
    st.caption(f"Área = nº de pixels × área real do pixel (≈ {larg_m:.0f} × {alt_m:.0f} m).")

    fg, _, _ = construir_camadas(
        raster      = persistencia,
        bounds      = bounds_ref,
        camada_nome = "Persistência (anos)",
        cmap        = "persistencia",
        opacidade   = opacidade,
        vmin        = 0,
        vmax        = n_anos,
    )

    st_folium(
        mapa_base,
        feature_group_to_add=fg,
        height=560,
        use_container_width=True,
        key="mapa_jundiai",
        returned_objects=[],
    )

    st.markdown(_legenda_persistencia(n_anos), unsafe_allow_html=True)

    with st.expander("ℹ️ Como interpretar"):
        st.markdown(_texto_classes_persistencia(n_anos))
        st.caption(
            "Hotspot = LST acima de μ + 2σ do município, calculado ano a ano "
            "(é uma anomalia relativa àquele ano, não um valor absoluto de calor). "
            "Pixels sem dado de LST em um ano contam como não-hotspot naquele ano."
        )

# ── Página: Zonas Prioritárias ────────────────────────────────────────────────
elif pagina == "🎯 Zonas Prioritárias":
    st.subheader("🎯 Zonas Prioritárias para Intervenção")
    st.markdown("Cruzamento da **Persistência de Calor** com o **Déficit de Vegetação (NDVI)** para direcionamento de recursos.")

    n_anos = len(anos_ok)
    if n_anos < 3:
        st.warning("São necessários ao menos 3 anos de dados em `data/` para classificar as zonas.")
        st.stop()

    ano_ref = max(anos_ok)
    lim = limiar_cronico(n_anos)

    limiar_ndvi = st.slider(
        "Limiar Crítico de NDVI (inflexão do SHAP: 0,65–0,70)",
        min_value=0.0, max_value=0.8, value=NDVI_LIMIAR_PADRAO, step=0.05,
        help="Valores de NDVI abaixo deste limiar perdem a capacidade termodinâmica de mitigar a ilha de calor. "
             "O padrão (0,65) é o início da faixa de inflexão encontrada na análise SHAP do TCC."
    )
    st.caption(f"Hotspot crônico = hotspot em ≥ {lim} de {n_anos} anos · NDVI de referência: {ano_ref}.")

    with st.spinner("Cruzando matrizes e calculando prioridades..."):
        persistencia, bounds_ref = _persistencia(anos_ok)
        ndvi_ref, _, _ = _banda(ano_ref, 2)

        if ndvi_ref.shape != persistencia.shape:
            st.error("⚠️ A grade do NDVI não coincide com a da persistência. "
                     "Exporte todos os rasters com a mesma grade.")
            st.stop()

        prioridade = np.full(persistencia.shape, np.nan, dtype=np.float32)

        c_cronico       = persistencia >= lim
        c_intermitente  = (persistencia >= 2) & (persistencia < lim)
        c_ndvi_baixo    = ndvi_ref < limiar_ndvi
        c_ndvi_razoavel = ndvi_ref >= limiar_ndvi

        prioridade[c_intermitente & c_ndvi_baixo] = 1   # Amarelo
        prioridade[c_cronico & c_ndvi_razoavel]   = 2   # Laranja
        prioridade[c_cronico & c_ndvi_baixo]      = 3   # Vermelho
        prioridade[np.isnan(persistencia)]        = np.nan

    pixel_km2, larg_m, alt_m = area_pixel_km2(ano_ref)
    area_vermelha = np.sum(prioridade == 3) * pixel_km2
    area_laranja  = np.sum(prioridade == 2) * pixel_km2
    area_amarela  = np.sum(prioridade == 1) * pixel_km2

    c1, c2, c3 = st.columns(3)
    c1.metric("🔴 Intervenção Urgente", f"{area_vermelha:.1f} km²")
    c2.metric("🟠 Monitoramento", f"{area_laranja:.1f} km²")
    c3.metric("🟡 Prevenção", f"{area_amarela:.1f} km²")

    fg, _, _ = construir_camadas(
        raster      = prioridade,
        bounds      = bounds_ref,
        camada_nome = "Prioridade de Intervenção",
        cmap        = "prioridades",
        opacidade   = opacidade,
        vmin        = 1,
        vmax        = 3,
    )

    st_folium(
        mapa_base,
        feature_group_to_add=fg,
        height=560,
        use_container_width=True,
        key="mapa_jundiai",
        returned_objects=[],
    )

    st.markdown(f"""
<div style='padding:16px; background-color:#f8f9fa; border-radius:8px; border-left: 5px solid #007bff; margin-top:10px;'>
<h4 style='margin-top:0; color:#333;'>Guia de Ação para o Gestor Público</h4>

<div style="margin-bottom:8px;">
<span style="background:#f44336;display:inline-block;width:18px;height:18px;border-radius:4px;vertical-align:middle;margin-right:8px; border:1px solid #ccc;"></span>
<strong>Intervenção Urgente (Vermelho):</strong> Hotspots crônicos (≥ {lim} de {n_anos} anos) com grave déficit de vegetação.<br>
<span style="color:#555; font-size:0.9em; margin-left:30px;"><em>Ação Recomendada:</em> Prioridade 1 para campanhas de arborização viária, incentivos a telhados verdes e exigência imediata de cota de permeabilidade em novos lotes.</span>
</div>

<div style="margin-bottom:8px;">
<span style="background:#ff9800;display:inline-block;width:18px;height:18px;border-radius:4px;vertical-align:middle;margin-right:8px; border:1px solid #ccc;"></span>
<strong>Monitorar (Laranja):</strong> Hotspots crônicos que já possuem vegetação razoável.<br>
<span style="color:#555; font-size:0.9em; margin-left:30px;"><em>Ação Recomendada:</em> A anomalia térmica aqui provavelmente não será resolvida com mais árvores. Investigar fatores omitidos como densidade de construção (cânion urbano) ou calor antropogênico.</span>
</div>

<div>
<span style="background:#ffeb3b;display:inline-block;width:18px;height:18px;border-radius:4px;vertical-align:middle;margin-right:8px; border:1px solid #ccc;"></span>
<strong>Prevenção (Amarelo):</strong> Áreas que aquecem de forma intermitente e possuem pouca vegetação.<br>
<span style="color:#555; font-size:0.9em; margin-left:30px;"><em>Ação Recomendada:</em> Foco preventivo do Plano Diretor para evitar que essas áreas se consolidem como ilhas de calor estruturais no médio prazo.</span>
</div>
</div>
""", unsafe_allow_html=True)
