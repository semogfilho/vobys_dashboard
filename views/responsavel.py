# -*- coding: utf-8 -*-
import streamlit as st
import pandas as pd
from queries import get_listas_schemas_responsaveis


# --- CÁLCULO SEGURO DAS MÉTRICAS ---
def safe_sum(df_target, col_name):
    return df_target[col_name].sum() if col_name in df_target.columns else 0


def render(conn, ano_selecionado, mes_chave, meses_disponiveis):
    mes_int = int(mes_chave)
    ano_exibicao = ano_selecionado

    # Ajuste para identificar o 13º
    if mes_int == 13:
        mes_exibicao = "13º"
    else:
        meses_map = {
            1: 'Jan', 2: 'Fev', 3: 'Mar', 4: 'Abr', 5: 'Mai', 6: 'Jun',
            7: 'Jul', 8: 'Ago', 9: 'Set', 10: 'Out', 11: 'Nov', 12: 'Dez'
        }
        mes_exibicao = meses_map.get(mes_int, "")

    # Regra de competência e tipo de folha:
    # No banco, o 13º é gravado com MES = 12 e ID_TIPO_FOLHA = 1000003
    if mes_int == 13:
        mes_consulta = 13
        filtro_tipo_folha = (
            " AND ("
            " t.ID_TIPO_FOLHA = 1000003"
            " OR UPPER(t.DESCRICAO_TIPO) LIKE '%GRAT%NATAL%'"
            " OR UPPER(t.DESCRICAO_TIPO) LIKE '%13%'"
            " OR UPPER(t.DESCRICAO_TIPO) LIKE '%DECIMO%'"
            " )"
        )
    else:
        mes_consulta = mes_int
        filtro_tipo_folha = (
            " AND COALESCE(t.ID_TIPO_FOLHA, -1) <> 1000003"
            " AND UPPER(t.DESCRICAO_TIPO) NOT LIKE '%GRAT%NATAL%'"
            " AND UPPER(t.DESCRICAO_TIPO) NOT LIKE '%13%'"
            " AND UPPER(t.DESCRICAO_TIPO) NOT LIKE '%DECIMO%'"
        )

    # --- CSS ---
    st.markdown("""
        <style>
            .block-container { padding-top: 1rem !important; }
            .resumo-header { background-color: #1e3a8a; padding: 10px 15px; border-radius: 6px; color: white; font-weight: bold; margin-bottom: 15px; }
            .sub-bloco-titulo { font-size: 0.85rem !important; font-weight: bold !important; letter-spacing: 0.5px; margin-bottom: 6px !important; margin-top: 4px !important; }
        </style>
    """, unsafe_allow_html=True)

    def colorir_status(row):
        if row['STATUS ATUAL'] == 'ABERTA':
            return ['background-color: #fff5f5; color: #c92a2a; font-weight: 500;'] * len(row)
        return ['background-color: #f4fbf7; color: #2b8a3e; font-weight: normal;'] * len(row)

    def destacar_qtd_fechadas(val):
        try:
            num = int(val)
        except (TypeError, ValueError):
            return ''
        if num > 0:
            return 'color: #2b8a3e; font-weight: 800; font-size: 16px;'
        return 'font-size: 14px;'

    st.title(f".. Painel de Controle ({mes_exibicao}/{ano_exibicao})")

    # --- LÓGICA DE DADOS ---
    schemas_jose, schemas_pedro, schemas_armando, schemas_deividy, schemas_sarah = get_listas_schemas_responsaveis()
    cursor = conn.cursor()

    todos_schemas_banco = []
    try:
        cursor.execute(
            "SELECT owner FROM all_tables WHERE table_name = 'FOLHA_FUNC' "
            "AND owner LIKE 'SW_%' AND owner NOT IN ('SW_PUBLICO', 'SW_MODELO') ORDER BY owner"
        )
        todos_schemas_banco = [row[0] for row in cursor.fetchall()]
    except Exception:
        todos_schemas_banco = sorted(list(set(
            schemas_jose + schemas_pedro + schemas_armando + schemas_deividy + schemas_sarah
        )))

    schemas_com_folha, schemas_com_estag = set(), set()
    try:
        cursor.execute("SELECT owner FROM all_tables WHERE table_name = 'FOLHA' AND owner LIKE 'SW_%'")
        schemas_com_folha = set(row[0] for row in cursor.fetchall())
        cursor.execute("SELECT owner FROM all_tables WHERE table_name = 'ESTAG_FOLHA' AND owner LIKE 'SW_%'")
        schemas_com_estag = set(row[0] for row in cursor.fetchall())
    except Exception:
        pass

    ano_consulta = ano_selecionado
    resultados = []

    for schema in todos_schemas_banco:
        resp = 'DEMAIS'
        if schema in schemas_jose:
            resp = 'JOSE GOMES'
        elif schema in schemas_pedro:
            resp = 'PEDRO MENDES'
        elif schema in schemas_armando:
            resp = 'ARMANDO'
        elif schema in schemas_deividy:
            resp = 'DEIVIDY'
        elif schema in schemas_sarah:
            resp = 'SARAH'

        n_tot, n_ab, e_tot, e_ab = 0, 0, 0, 0
        chaves_lista = []

        if schema in schemas_com_folha:
            sql_n_tot = (
                f"SELECT COUNT(*) "
                f"FROM {schema}.FOLHA f "
                f"LEFT JOIN SW_PUBLICO.FOLHA_TAB_TIPO t ON f.ID_TIPO_FOLHA = t.ID_TIPO_FOLHA "
                f"WHERE f.ANO = {ano_consulta} AND f.MES = {mes_consulta}{filtro_tipo_folha}"
            )
            cursor.execute(sql_n_tot)
            n_tot = cursor.fetchone()[0]

            sql_n_ab = (
                f"SELECT f.CHAVE_FOLHA || ' (' || COALESCE(t.DESCRICAO_TIPO, 'TIPO ' || f.ID_TIPO_FOLHA) || ')' "
                f"FROM {schema}.FOLHA f "
                f"LEFT JOIN SW_PUBLICO.FOLHA_TAB_TIPO t ON f.ID_TIPO_FOLHA = t.ID_TIPO_FOLHA "
                f"WHERE f.ANO = {ano_consulta} AND f.MES = {mes_consulta} "
                f"AND f.DATA_FECHAMENTO IS NULL{filtro_tipo_folha} "
                f"ORDER BY CASE WHEN UPPER(COALESCE(t.DESCRICAO_TIPO, '')) LIKE '%ORDIN%' THEN 1 ELSE 2 END, "
                f"COALESCE(t.DESCRICAO_TIPO, ''), f.CHAVE_FOLHA"
            )
            n_rows = cursor.execute(sql_n_ab).fetchall()
            n_ab = len(n_rows)
            chaves_lista.extend([r[0] for r in n_rows])

        if schema in schemas_com_estag:
            sql_e_tot = (
                f"SELECT COUNT(*) "
                f"FROM {schema}.ESTAG_FOLHA ef "
                f"LEFT JOIN SW_PUBLICO.FOLHA_TAB_TIPO t ON ef.ID_TIPO_FOLHA = t.ID_TIPO_FOLHA "
                f"WHERE ef.ANO = {ano_consulta} AND ef.MES = {mes_consulta}{filtro_tipo_folha}"
            )
            cursor.execute(sql_e_tot)
            e_tot = cursor.fetchone()[0]

            sql_e_ab = (
                f"SELECT ef.MASCARA || ' (' || COALESCE(t.DESCRICAO_TIPO, 'TIPO ' || ef.ID_TIPO_FOLHA) || ')' "
                f"FROM {schema}.ESTAG_FOLHA ef "
                f"LEFT JOIN SW_PUBLICO.FOLHA_TAB_TIPO t ON ef.ID_TIPO_FOLHA = t.ID_TIPO_FOLHA "
                f"WHERE ef.ANO = {ano_consulta} AND ef.MES = {mes_consulta} "
                f"AND ef.DATA_FECHAMENTO IS NULL{filtro_tipo_folha} "
                f"ORDER BY CASE WHEN UPPER(COALESCE(t.DESCRICAO_TIPO, '')) LIKE '%ORDIN%' THEN 1 ELSE 2 END, "
                f"COALESCE(t.DESCRICAO_TIPO, ''), ef.MASCARA"
            )
            e_rows = cursor.execute(sql_e_ab).fetchall()
            e_ab = len(e_rows)
            chaves_lista.extend([r[0] for r in e_rows])

        if (n_tot + e_tot) > 0:
            resultados.append({
                'RESPONSAVEL': resp,
                'ORGAO': schema.replace('SW_', ''),
                'STATUS': 'ABERTA' if (n_ab + e_ab) > 0 else 'FECHADA',
                'CHAVES': ", ".join(chaves_lista),
                'N_TOT': n_tot,
                'N_AB': n_ab,
                'E_TOT': e_tot,
                'E_AB': e_ab
            })

    cursor.close()

    # --- CORREÇÃO: Inicialização Blindada ---
    cols_esperadas = ['RESPONSAVEL', 'ORGAO', 'STATUS', 'CHAVES', 'N_TOT', 'N_AB', 'E_TOT', 'E_AB']

    if resultados:
        df = pd.DataFrame(resultados)
    else:
        df = pd.DataFrame(columns=cols_esperadas)
        for col in ['N_TOT', 'N_AB', 'E_TOT', 'E_AB']:
            df[col] = 0

    df['QTD FECHADAS'] = (df['N_TOT'] + df['E_TOT']) - (df['N_AB'] + df['E_AB'])

    # --- RESUMO CONSOLIDADO ---
    st.markdown('<div class="resumo-header">📊 CONSOLIDADO GERAL DO PERÍODO:</div>', unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**[BALANÇO DE ESTRUTURAS - ÓRGÃOS]**")
        c1, c2, c3 = st.columns(3)
        c1.metric("Total Órgãos", len(df))
        c2.metric("Total Abertos", df['STATUS'].value_counts().get('ABERTA', 0))
        c3.metric("Total Fechados", df['STATUS'].value_counts().get('FECHADA', 0))

    ab_geral = df[['N_AB', 'E_AB']].sum().sum()
    tot_geral = df[['N_TOT', 'E_TOT']].sum().sum()
    concluido = ((tot_geral - ab_geral) / tot_geral * 100) if tot_geral > 0 else 0

    with col2:
        st.markdown("**[BALANÇO DE PRODUTIVIDADE - FOLHAS FÍSICAS]**")
        c1, c2, c3 = st.columns(3)
        c1.metric("Volumetria Total", int(tot_geral))
        c2.metric("Folhas Abertas", int(ab_geral))
        c3.metric("Folhas Fechadas", int(df['QTD FECHADAS'].sum()))

    col_info, col_btn = st.columns([0.65, 0.35])

    with col_info:
        st.info(
            f"📈 **Indicador de Performance:** O sistema já concluiu {concluido:.1f}% "
            f"da volumetria de **Folhas Físicas**. Restam {int(ab_geral)} folhas pendentes."
        )

    with col_btn:
        st.markdown("""
            <style>
                .container-botao-pendencia {
                    display: flex;
                    align-items: center;
                    gap: 10px;
                }
                .container-botao-pendencia .stPopover {
                    margin-top: -35px;
                    margin-left: 10px;
                }
                div[data-testid="stPopoverBody"] {
                    width: 1000px !important;
                    max-width: 1000px !important;
                    left: -200px !important;
                }
                [data-testid="stPopover"] {
                    width: 100% !important;
                }
            </style>
        """, unsafe_allow_html=True)

        with st.popover("Ver Pendências", width="content"):
            st.markdown("### 📋 Folhas Abertas")
            df_abertas = df[(df['N_AB'] > 0) | (df['E_AB'] > 0)]

            if not df_abertas.empty:
                st.dataframe(
                    df_abertas[['ORGAO', 'RESPONSAVEL', 'N_AB', 'E_AB', 'CHAVES']],
                    column_config={
                        "ORGAO": "Órgão",
                        "RESPONSAVEL": "RESP",
                        "N_AB": "Normais",
                        "E_AB": "Estagiários",
                        "CHAVES": "Composição"
                    },
                    hide_index=True,
                    width="stretch"
                )
            else:
                st.success("Tudo processado! Nenhuma pendência encontrada.")

    st.markdown('<div class="resumo-header">📊 Produtividade por Responsável</div>', unsafe_allow_html=True)

    # --- LISTAGEM RESPONSÁVEIS ---
    for responsavel in ['JOSE GOMES', 'PEDRO MENDES', 'ARMANDO', 'DEIVIDY', 'SARAH', 'DEMAIS']:
        df_resp = df[df['RESPONSAVEL'] == responsavel]
        if df_resp.empty:
            continue

        df_resp = df_resp.sort_values(by=['STATUS'], ascending=[True])

        tot_geral_resp = safe_sum(df_resp, 'N_TOT') + safe_sum(df_resp, 'E_TOT')
        ab_geral_resp = safe_sum(df_resp, 'N_AB') + safe_sum(df_resp, 'E_AB')
        indice = ((tot_geral_resp - ab_geral_resp) / tot_geral_resp * 100) if tot_geral_resp > 0 else 0

        qtd_abertos = df_resp[df_resp['STATUS'] == 'ABERTA'].shape[0]
        qtd_fechados = df_resp[df_resp['STATUS'] == 'FECHADA'].shape[0]

        titulo = (
            f"👤 RESPONSÁVEL: {responsavel} | 🏛️ Órgãos: {len(df_resp)} "
            f"({qtd_abertos} Abertos / {qtd_fechados} Fechados) "
            f"| 📄 [VOLUMETRIA]: {int(tot_geral_resp)} | 🎯 ÍNDICE: {indice:.1f}%"
        )

        with st.expander(titulo):
            ca, cb = st.columns(2)
            with ca:
                st.markdown('<p class="sub-bloco-titulo">[VOLUMETRIA: NORMAL]</p>', unsafe_allow_html=True)
                g1, g2 = st.columns(2)
                g1.metric("Total Normais", int(safe_sum(df_resp, 'N_TOT')))
                g2.metric("Abertas Normais", int(safe_sum(df_resp, 'N_AB')))
            with cb:
                st.markdown('<p class="sub-bloco-titulo">[VOLUMETRIA: ESTAGIÁRIO]</p>', unsafe_allow_html=True)
                g1, g2 = st.columns(2)
                g1.metric("Total Estag", int(safe_sum(df_resp, 'E_TOT')))
                g2.metric("Abertas Estag", int(safe_sum(df_resp, 'E_AB')))

            st.markdown("---")
            df_resp_styled = (
                df_resp[['ORGAO', 'STATUS', 'QTD FECHADAS', 'CHAVES']]
                .rename(columns={
                    'ORGAO': 'ÓRGÃO / SCHEMA',
                    'STATUS': 'STATUS ATUAL',
                    'CHAVES': 'COMPOSIÇÃO DAS FOLHAS ABERTAS'
                })
                .style.apply(colorir_status, axis=1)
                .map(destacar_qtd_fechadas, subset=['QTD FECHADAS'])
            )
            st.dataframe(df_resp_styled, width='stretch', hide_index=True)

