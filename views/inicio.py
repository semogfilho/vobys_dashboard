# -*- coding: utf-8 -*-
import json
import re
import time
import pandas as pd
import streamlit as st

from queries import get_query_detalhe_erros


def _condicao_mes_siafe(ano_selecionado, mes_chave):
    ano_int = int(ano_selecionado)
    mes_int = int(mes_chave)
    if mes_int == 13:
        return (
            f"ANO = {ano_int} AND ("
            f"(MES = 12 AND ("
            f"UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%13/%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%13-%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%GRAT%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%DECIMO%'"
            f")) OR MES = 13)"
        )
    return f"ANO = {ano_int} AND MES = {mes_int}"


def _extrair_linha_descricao(descricao):
    if not descricao:
        return None
    m = re.search(r"linha\s+(\d+)", str(descricao), flags=re.IGNORECASE)
    return int(m.group(1)) if m else None


def _extrair_json_blob(blob_val):
    if blob_val is None:
        return None
    raw_bytes = blob_val.read() if hasattr(blob_val, "read") else bytes(blob_val)
    if not raw_bytes:
        return None

    txt = raw_bytes.decode("utf-8", errors="replace")
    ini = txt.find("{")
    fim = txt.rfind("}")
    if ini == -1 or fim == -1 or fim < ini:
        return None

    return json.loads(txt[ini : fim + 1])


def _formatar_moeda_br(valor):
    val = float(valor or 0.0)
    return f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _buscar_detalhes_status_o(conn, ano_selecionado, mes_chave):
    where_periodo = _condicao_mes_siafe(ano_selecionado, mes_chave)

    sql = f"""
        SELECT
            sei.ID_SIAFE_EVENTO_INTEGRACAO,
            sei.CHAVE_FOLHA,
            sei.RECIBO,
            sei.STATUS_VOBYS,
            sei.IND_TIPO_REQUISICAO,
            soe.DESCRICAO,
            seip.JSON AS PAYLOAD_BLOB
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO sei
        JOIN sw_publico.Siafe_Ocorrencia_Evento soe
          ON soe.id_siafe_evento_integracao = sei.id_siafe_evento_integracao
        JOIN sw_publico.Siafe_Evento_Integ_Payload seip
          ON seip.id_siafe_evento_integracao = sei.id_siafe_evento_integracao
        WHERE UPPER(TRIM(sei.STATUS_VOBYS)) = 'O'
          AND {where_periodo}
        ORDER BY sei.ID_SIAFE_EVENTO_INTEGRACAO DESC, soe.id_siafe_ocorrencia_evento
    """

    mapeamento_tipos = {
        "V1": "COLABORADOR",
        "V2": "CREDITO",
        "V3": "ORÇAMENTÁRIO",
        "V4": "PATRONAL",
    }

    registros = []
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(sql)
        for id_evento, chave_folha, recibo, status_vobys, tipo_req, descricao, blob_val in cur.fetchall():
            linha_num = _extrair_linha_descricao(descricao)
            if linha_num is None:
                continue

            payload = _extrair_json_blob(blob_val)
            if not payload:
                continue

            pagamentos = payload.get("pagamentos") or []
            item = pagamentos[linha_num - 1] if 1 <= linha_num <= len(pagamentos) else {}

            tipo_limpo = str(tipo_req or "").strip().upper()
            tipo_label = mapeamento_tipos.get(tipo_limpo, tipo_limpo)

            registros.append({
                "ID EVENTO": id_evento,
                "CHAVE FOLHA": chave_folha,
                "RECIBO": recibo,
                "TIPO REQUISIÇÃO": tipo_label,
                "UNIDADE": payload.get("codigoUnidadeSistemaExterno"),
                "ID TIPO FOLHA": payload.get("idTipoFolha"),
                "CÓD. EXTERNO": payload.get("codigoExterno"),
                "CÓD. RELATÓRIO": payload.get("codigoRelatorioFolhaPagamento"),
                "LINHA": linha_num,
                "RUBRICA": item.get("codigoRubrica"),
                "REGIME": item.get("regimePrevidenciario"),
                "VÍNCULO": item.get("tipoVinculo"),
                "VALOR": _formatar_moeda_br(item.get("valor")),
                "VALOR DESCONTO": _formatar_moeda_br(item.get("valorDesconto")),
                "MOTIVO / DESCRIÇÃO": descricao,
            })
    finally:
        if cur is not None:
            cur.close()

    colunas = [
        "ID EVENTO",
        "CHAVE FOLHA",
        "RECIBO",
        "TIPO REQUISIÇÃO",
        "UNIDADE",
        "ID TIPO FOLHA",
        "CÓD. EXTERNO",
        "CÓD. RELATÓRIO",
        "LINHA",
        "RUBRICA",
        "REGIME",
        "VÍNCULO",
        "VALOR",
        "VALOR DESCONTO",
        "MOTIVO / DESCRIÇÃO",
    ]
    return pd.DataFrame(registros, columns=colunas)


def _executar_consulta_e_exibir(conn, ano_selecionado, mes_chave):
    cursor = None
    where_periodo = _condicao_mes_siafe(ano_selecionado, mes_chave)

    sql = f"""
        SELECT
            CASE
                WHEN STATUS_VOBYS = 'P' THEN 'PENDENTE'
                WHEN STATUS_VOBYS = 'T' THEN 'TRANSMITIDO'
                WHEN STATUS_VOBYS = 'V' THEN 'VALIDADO'
                WHEN STATUS_VOBYS = 'A' THEN 'ABERTO'
                WHEN STATUS_VOBYS = 'F' THEN 'FECHADO'
                WHEN STATUS_VOBYS = 'I' THEN 'INCONSISTENCIA DE CADASTRO'
                WHEN STATUS_VOBYS = 'O' THEN 'OUTRAS INCONSISTENCIA'
                WHEN STATUS_VOBYS = 'E' THEN 'ERRO'
                WHEN STATUS_VOBYS = 'X' THEN 'EXCLUIDO'
                ELSE 'ABERTO'
            END AS STATUS,
            IND_TIPO_REQUISICAO AS TIPO,
            COUNT(*) AS QTD
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO
        WHERE {where_periodo}
        GROUP BY STATUS_VOBYS, IND_TIPO_REQUISICAO
    """

    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()

        cols_req = ['COLABORADOR', 'CREDITO', 'ORCAMENTARIO', 'PATRONAL']

        if not rows:
            df_pivot = pd.DataFrame(columns=[
                'STATUS', *cols_req, 'TOTAL', 'STATUS_INTEGRA'
            ])
        else:
            df_bruto = pd.DataFrame(rows, columns=['STATUS', 'TIPO', 'QTD'])
            df_bruto['TIPO'] = df_bruto['TIPO'].astype(str).str.upper().str.strip()
            df_bruto = df_bruto.groupby(['STATUS', 'TIPO'], as_index=False)['QTD'].sum()
            df_pivot = df_bruto.pivot(index='STATUS', columns='TIPO', values='QTD').fillna(0).astype(int).reset_index()

            for col in ['V1', 'V2', 'V3', 'V4']:
                if col not in df_pivot.columns:
                    df_pivot[col] = 0
            df_pivot = df_pivot.rename(columns={
                'V1': 'COLABORADOR',
                'V2': 'CREDITO',
                'V3': 'ORCAMENTARIO',
                'V4': 'PATRONAL'
            })
            for c in cols_req:
                if c not in df_pivot.columns:
                    df_pivot[c] = 0

            df_pivot = df_pivot[['STATUS', *cols_req]]
            df_pivot['TOTAL'] = df_pivot[cols_req].sum(axis=1)
            df_pivot['STATUS_INTEGRA'] = df_pivot['STATUS'].astype(str).str.strip().str.upper()

        total_geral = int(df_pivot["TOTAL"].sum()) if "TOTAL" in df_pivot.columns else 0
        total_abertos = int(df_pivot[df_pivot['STATUS_INTEGRA'] == 'ABERTO']['TOTAL'].sum()) if not df_pivot.empty and 'STATUS_INTEGRA' in df_pivot.columns else 0
        total_erros = int(df_pivot[df_pivot['STATUS_INTEGRA'].str.contains('ERRO|INCONSISTENCIA|EXCLUIDO', na=False)]['TOTAL'].sum()) if not df_pivot.empty and 'STATUS_INTEGRA' in df_pivot.columns else 0
        pct_erros = (total_erros / total_geral * 100) if total_geral > 0 else 0.0

        total_fechados = int(df_pivot[df_pivot['STATUS_INTEGRA'] == 'FECHADO']['TOTAL'].sum()) if not df_pivot.empty and 'STATUS_INTEGRA' in df_pivot.columns else 0
        total_transmitidos = int(df_pivot[df_pivot['STATUS_INTEGRA'] == 'TRANSMITIDO']['TOTAL'].sum()) if not df_pivot.empty and 'STATUS_INTEGRA' in df_pivot.columns else 0
        total_validados = int(df_pivot[df_pivot['STATUS_INTEGRA'] == 'VALIDADO']['TOTAL'].sum()) if not df_pivot.empty and 'STATUS_INTEGRA' in df_pivot.columns else 0

        total_eficientes = total_fechados + total_transmitidos + total_validados + total_abertos
        taxa_eficiencia = (total_eficientes / total_geral * 100) if total_geral > 0 else 0.0

        st.caption(f"Última leitura no banco: {time.strftime('%H:%M:%S')}")

        c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 0.7])

        with c1:
            st.metric(".. Volume Total", int(total_geral))
        with c2:
            st.metric(".. Total Aberto", int(total_abertos))
        with c3:
            st.metric(".. Inconsistências / Erros/ Excluidos", int(total_erros), f"{pct_erros:.1f}% Impacto", delta_color="inverse")
        with c4:
            st.metric("Taxa de Eficiência", f"{taxa_eficiencia:.1f}%")

        with c5:
            st.write("Ações")
            if total_erros > 0:
                with st.popover("Ver Erros/Excluidos"):
                    col_pop_btn, col_pop_titulo = st.columns([1, 3])

                    with col_pop_btn:
                        if st.button("🔄 Atualizar", key="btn_refresh_erros"):
                            st.cache_data.clear()
                            st.rerun()

                    with col_pop_titulo:
                        st.markdown("### ⚠️ Detalhes dos Erros de Integração")

                    query = get_query_detalhe_erros(ano_selecionado, int(mes_chave))
                    df_detalhe = pd.read_sql(query, conn)

                    if 'TIPO_REQ' in df_detalhe.columns:
                        df_detalhe['TIPO_REQ'] = df_detalhe['TIPO_REQ'].astype(str).str.strip().str.upper()
                        mapeamento_tipos = {
                            'V1': 'COLABORADOR',
                            'V2': 'CREDITO',
                            'V3': 'ORÇAMENTÁRIO',
                            'V4': 'PATRONAL'
                        }
                        df_detalhe['TIPO_REQ'] = df_detalhe['TIPO_REQ'].map(mapeamento_tipos).fillna(df_detalhe['TIPO_REQ'])

                    df_exibicao = df_detalhe.copy()
                    df_exibicao['LINK_LIMPO'] = df_exibicao['LINK_EVENTO'].str.replace('/alterar', '', regex=False)

                    st.dataframe(
                        df_exibicao[[
                            'LINK_LIMPO',
                            'TIPO_REQ',
                            'NUM_RECIBO',
                            'DESCRICAO',
                            'CODIGO_SEFAZ',
                            'TIPO_ARQUIVO',
                            'CODIGO_RELATORIO',
                            'DATA_PROCESSAMENTO'
                        ]],
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "LINK_LIMPO": st.column_config.LinkColumn("ID EVENTO", display_text=r"evento-transmissao/(\d+)"),
                            "TIPO_REQ": st.column_config.TextColumn("TIPO REQUISIÇÃO"),
                            "NUM_RECIBO": st.column_config.TextColumn("Nº RECIBO"),
                            "DESCRICAO": st.column_config.TextColumn("MOTIVO DO ERRO"),
                            "CODIGO_SEFAZ": st.column_config.TextColumn("COD_SEFAZ"),
                            "TIPO_ARQUIVO": st.column_config.TextColumn("TIPO ARQUIVO"),
                            "CODIGO_RELATORIO": st.column_config.TextColumn("CÓD. RELATÓRIO"),
                            "DATA_PROCESSAMENTO": st.column_config.DatetimeColumn("DATA PROCESSAMENTO", format="DD/MM/YYYY HH:mm:ss")
                        }
                    )

        df_visual = df_pivot.drop(columns=['STATUS_INTEGRA'])
        cols_soma = [c for c in df_visual.columns if c != 'STATUS']
        row_total = pd.DataFrame(
            [["TOTAL GERAL"] + [int(df_visual[c].sum()) for c in cols_soma]],
            columns=df_visual.columns
        )
        df_final = pd.concat([df_visual, row_total], ignore_index=True)

        def aplicar_estilo(row):
            if "ERRO" in str(row['STATUS']).upper() or "INCONSISTENCIA" in str(row['STATUS']).upper():
                return ['background-color: #fce8e6'] * len(row)
            if row['STATUS'] == 'TOTAL GERAL':
                return ['background-color: #343a40; color: white'] * len(row)
            return [''] * len(row)

        st.dataframe(df_final.style.apply(aplicar_estilo, axis=1), width="stretch", hide_index=True)

        # --- EXPANDER NA PRÓPRIA TELA PARA OUTRAS INCONSISTENCIA (STATUS_VOBYS = 'O') ---
        qtd_outras_inc = int(
            df_pivot[df_pivot['STATUS'] == 'OUTRAS INCONSISTENCIA']['TOTAL'].sum()
        ) if not df_pivot.empty and 'STATUS' in df_pivot.columns else 0

        if qtd_outras_inc > 0:
            with st.expander(
                f"📋 OUTRAS INCONSISTENCIA (Status 'O') — {qtd_outras_inc} registro(s) [Clique para expandir]",
                expanded=False,
            ):
                df_status_o = _buscar_detalhes_status_o(conn, ano_selecionado, mes_chave)
                if df_status_o.empty:
                    st.info("Nenhuma ocorrência detalhada encontrada para STATUS_VOBYS = 'O' no período selecionado.")
                else:
                    st.dataframe(
                        df_status_o,
                        width="stretch",
                        hide_index=True,
                        column_order=list(df_status_o.columns),
                    )

    except Exception as e:
        st.error(f"Erro ao processar: {e}")
    finally:
        if cursor is not None:
            cursor.close()


@st.fragment(run_every=10)
def _bloco_auto_10s(conn, ano_selecionado, mes_chave):
    _executar_consulta_e_exibir(conn, ano_selecionado, mes_chave)


@st.fragment(run_every=None)
def _bloco_manual(conn, ano_selecionado, mes_chave):
    _executar_consulta_e_exibir(conn, ano_selecionado, mes_chave)


def render(conn, ano_selecionado, mes_chave, meses_disponiveis):
    # --- CSS PARA ESTILO, ALINHAMENTO E ALARGAMENTO DO POPOVER ---
    st.markdown("""
        <style>
            .block-container { padding-top: 1rem !important; padding-bottom: 1rem !important; }

            /* FORÇA O POPOVER A TER O DOBRO DO TAMANHO */
            div[data-testid="stPopoverBody"] {
                width: 950px !important;
                max-width: 950px !important;
                position: relative;
                left: -20px;
            }

            /* Ajuste geral do componente do popover */
            [data-testid="stPopover"] { width: 100% !important; }
            div[data-testid="stVerticalBlock"] > div:has(h3) { margin-top: -15px !important; }
        </style>
    """, unsafe_allow_html=True)

    st.title(".. Resumo de Integração - Status Siafe")
    st.markdown(f"**Visão consolidada por tipo de requisição de {meses_disponiveis[mes_chave]}/{ano_selecionado}.**")
    st.markdown("---")

    # --- CONTROLE DE ATUALIZAÇÃO AUTOMÁTICA ---
    if "toggle_auto_refresh_siafe" not in st.session_state:
        st.session_state["toggle_auto_refresh_siafe"] = False

    col_t, col_c, col_b = st.columns([1.2, 2, 0.8])

    with col_t:
        st.toggle(
            "Ativar Atualização (10s)",
            key="toggle_auto_refresh_siafe"
        )

    auto_ativo = bool(st.session_state.get("toggle_auto_refresh_siafe", False))

    with col_b:
        if st.button("🔄 Agora", key="btn_atualizar_agora_siafe"):
            st.cache_data.clear()
            st.rerun()

    with col_c:
        if auto_ativo:
            st.caption("Atualização automática ativa a cada 10s...")
        else:
            st.caption("Atualização automática pausada.")

    if auto_ativo:
        _bloco_auto_10s(conn, ano_selecionado, mes_chave)
    else:
        _bloco_manual(conn, ano_selecionado, mes_chave)

