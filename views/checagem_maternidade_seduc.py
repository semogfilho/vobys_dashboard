# -*- coding: utf-8 -*-
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import streamlit as st
import pandas as pd
from queries import get_query_auditoria_maternidade_seduc


def _fmt_brl(valor):
    try:
        num = float(valor or 0)
    except (TypeError, ValueError):
        num = 0.0
    return f"R$ {num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_cpf(cpf) -> str:
    digitos = re.sub(r"\D", "", str(cpf or ""))
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return str(cpf or "").strip()


def _montar_vigencia(inicio, fim) -> str:
    ini = str(inicio or "").strip()
    end = str(fim or "").strip()
    if ini and end:
        return f"{ini} a {end}"
    return ini or end


def _buscar_folhas_seduc(conn, ano_int: int, mes_int: int) -> list[tuple[str, str]]:
    """Retorna lista ordenada [(id_folha, '02/2026-260'), ...] a partir de SW_SEDUC.folha."""
    cursor = conn.cursor()
    folhas = []
    try:
        cursor.execute(
            """
            SELECT column_name
            FROM all_tab_columns
            WHERE owner = 'SW_SEDUC'
              AND table_name = 'FOLHA'
            """
        )
        cols_existentes = {str(r[0]).upper() for r in cursor.fetchall()}

        expr_desc = "TO_CHAR(f.id_folha)"
        for candidata in ("CHAVE_FOLHA", "DESCRICAO", "MASCARA", "NOME_FOLHA"):
            if candidata in cols_existentes:
                expr_desc = f"NVL(TO_CHAR(f.{candidata}), TO_CHAR(f.id_folha))"
                break

        sql = f"""
            SELECT f.id_folha, {expr_desc}
            FROM SW_SEDUC.folha f
            WHERE f.ano = :ano
              AND f.mes = :mes
            ORDER BY f.id_folha
        """
        cursor.execute(sql, {"ano": ano_int, "mes": mes_int})
        for id_folha, desc_folha in cursor.fetchall():
            if id_folha is not None:
                folhas.append((str(id_folha).strip(), str(desc_folha or id_folha).strip()))
    except Exception:
        pass
    finally:
        cursor.close()
    return folhas


def _formatar_folhas_pag(texto, mapa_folhas: dict) -> str:
    if not texto:
        return ""

    partes_ordenadas = []
    vistos = set()

    for item in str(texto).split(","):
        item = item.strip()
        if not item:
            continue

        if ":" in item:
            esq, _dir = item.split(":", 1)
            esq = esq.strip()
            desc = mapa_folhas.get(esq, esq) if mapa_folhas else esq
        else:
            desc = mapa_folhas.get(item, item) if mapa_folhas else item

        desc = re.sub(r":[A-Za-z0-9_-]+$", "", str(desc)).strip()

        if desc and desc not in vistos:
            vistos.add(desc)
            partes_ordenadas.append(desc)

    return ", ".join(partes_ordenadas)


def _render_barra_folhas(slot, pct: float, label: str):
    pct_clamped = max(0.0, min(100.0, float(pct)))
    slot.markdown(
        f"""
        <div class="seduc-prog-wrap">
            <div class="seduc-prog-top">
                <span>{label}</span>
                <span>{pct_clamped:.0f}%</span>
            </div>
            <div class="seduc-prog-track">
                <div class="seduc-prog-fill" style="width: {pct_clamped:.1f}%;"></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _executar_query_folha(conn, ano_int: int, mes_int: int, folha_id: str | None):
    try:
        if folha_id is not None:
            sql = get_query_auditoria_maternidade_seduc(ano_int, mes_int, folhas_ids=[folha_id])
        else:
            sql = get_query_auditoria_maternidade_seduc(ano_int, mes_int)
    except TypeError:
        sql = get_query_auditoria_maternidade_seduc(ano_int, mes_int)

    cursor = conn.cursor()
    try:
        cursor.execute(sql, {"ano": ano_int, "mes": mes_int})
        cols = [d[0].upper() for d in cursor.description]
        rows = cursor.fetchall()
    finally:
        cursor.close()
    return cols, rows


def _consolidar_rows_por_cpf(cols: list[str], all_rows: list[tuple]) -> tuple[list[str], list[tuple]]:
    """Reconsolida VL_PAG_SEDUC_UNICO e QTD_LINHAS_PESSOA quando há múltiplas folhas."""
    if not all_rows:
        return cols, []

    df_tmp = pd.DataFrame(all_rows, columns=cols)
    if 'CPF_CHAVE' not in df_tmp.columns or 'VL_PAG_SEDUC' not in df_tmp.columns:
        return cols, all_rows

    df_tmp['VL_PAG_SEDUC'] = pd.to_numeric(df_tmp['VL_PAG_SEDUC'], errors='coerce').fillna(0.0)
    df_tmp['FOLHA_LIC_NUM'] = pd.to_numeric(df_tmp.get('FOLHA_LIC', 0), errors='coerce').fillna(0)
    df_tmp = df_tmp.sort_values(['CPF_CHAVE', 'FOLHA_LIC_NUM', 'COD_LIC']).reset_index(drop=True)

    counts = df_tmp.groupby('CPF_CHAVE')['CPF_CHAVE'].transform('count')
    primeira = df_tmp.groupby('CPF_CHAVE').cumcount() == 0

    df_tmp['QTD_LINHAS_PESSOA'] = counts.astype(int)
    df_tmp['VL_PAG_SEDUC_UNICO'] = df_tmp['VL_PAG_SEDUC'].where(primeira, 0.0)
    df_tmp = df_tmp.drop(columns=['FOLHA_LIC_NUM'], errors='ignore')

    cols_final = list(df_tmp.columns)
    rows_final = [tuple(x) for x in df_tmp.itertuples(index=False, name=None)]
    return cols_final, rows_final


def _carregar_payload_oracle(conn, ano_int: int, mes_int: int, barra_slot):
    folhas = _buscar_folhas_seduc(conn, ano_int, mes_int)
    mapa_folhas = {fid: desc for fid, desc in folhas}

    if not folhas:
        _render_barra_folhas(barra_slot, 50, "Consultando folhas SEDUC...")
        cols, rows = _executar_query_folha(conn, ano_int, mes_int, None)
        _render_barra_folhas(barra_slot, 100, "Folhas SEDUC carregadas")
        return cols, rows, mapa_folhas

    total_folhas = len(folhas)
    _render_barra_folhas(barra_slot, 0, f"0/{total_folhas} folhas")

    cols_ref = []
    acumulado = []
    concluidas = 0

    # Se a conexão Oracle não for thread-safe no seu pool, troque max_workers para 1.
    max_workers = min(4, total_folhas)
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futuros = {
                pool.submit(_executar_query_folha, conn, ano_int, mes_int, fid): (fid, desc)
                for fid, desc in folhas
            }
            for fut in as_completed(futuros):
                _fid, desc = futuros[fut]
                cols, rows = fut.result()
                if cols and not cols_ref:
                    cols_ref = cols
                acumulado.extend(rows)
                concluidas += 1
                _render_barra_folhas(
                    barra_slot,
                    (concluidas / total_folhas) * 100.0,
                    f"{concluidas}/{total_folhas} folhas · {desc}",
                )
    except Exception:
        # Fallback sequencial caso o driver bloqueie uso concorrente do mesmo conn
        cols_ref = []
        acumulado = []
        for idx, (fid, desc) in enumerate(folhas, start=1):
            cols, rows = _executar_query_folha(conn, ano_int, mes_int, fid)
            if cols and not cols_ref:
                cols_ref = cols
            acumulado.extend(rows)
            _render_barra_folhas(
                barra_slot,
                (idx / total_folhas) * 100.0,
                f"{idx}/{total_folhas} folhas · {desc}",
            )

    cols_final, rows_final = _consolidar_rows_por_cpf(cols_ref, acumulado)
    return cols_final, rows_final, mapa_folhas


def render(conn, ano_selecionado, mes_chave, meses_disponiveis):
    ano_int = int(ano_selecionado)
    mes_int = int(mes_chave)

    meses_map = {
        1: 'Jan', 2: 'Fev', 3: 'Mar', 4: 'Abr', 5: 'Mai', 6: 'Jun',
        7: 'Jul', 8: 'Ago', 9: 'Set', 10: 'Out', 11: 'Nov', 12: 'Dez', 13: '13º'
    }
    mes_exibicao = meses_map.get(mes_int, str(mes_int))

    st.markdown("""
        <style>
            .block-container { padding-top: 1rem !important; }
            .resumo-header {
                background-color: #1e3a8a;
                padding: 10px 15px;
                border-radius: 6px;
                color: white;
                font-weight: bold;
                margin-bottom: 15px;
            }
            .seduc-prog-wrap {
                margin: 8px 0 14px 0;
                padding: 10px 14px;
                border-radius: 10px;
                background: #f8fafc;
                border: 1px solid #e2e8f0;
            }
            .seduc-prog-top {
                display: flex;
                justify-content: space-between;
                font-size: 0.85rem;
                font-weight: 600;
                color: #1e3a8a;
                margin-bottom: 6px;
            }
            .seduc-prog-track {
                width: 100%;
                height: 10px;
                border-radius: 999px;
                background: #dbeafe;
                overflow: hidden;
            }
            .seduc-prog-fill {
                height: 100%;
                border-radius: 999px;
                background: linear-gradient(90deg, #1d4ed8, #0ea5e9, #38bdf8);
                background-size: 200% 100%;
                animation: seducPulse 1.2s linear infinite;
                transition: width 0.25s ease;
            }
            @keyframes seducPulse {
                0% { background-position: 0% 50%; }
                100% { background-position: 200% 50%; }
            }
        </style>
    """, unsafe_allow_html=True)

    st.title(f"🤱 Checagem Licença Maternidade — SEDUC ({mes_exibicao}/{ano_int})")
    st.caption("Auditoria de concomitância solicitada pelo Valdiano (rubricas 1553010, 1554787, 1555026, 2116209) — dedup por CPF.")

    # --- CACHE EM SESSION_STATE POR COMPETÊNCIA ---
    cache_key = f"maternidade_seduc_cache_{ano_int}_{mes_int}"
    col_cache, col_info = st.columns([0.25, 0.75])
    with col_cache:
        forcar_atualizacao = st.button("🔄 Atualizar do Oracle", key=f"btn_reload_{ano_int}_{mes_int}")

    if forcar_atualizacao or cache_key not in st.session_state:
        barra_slot = st.empty()
        try:
            cols, rows, mapa_folhas = _carregar_payload_oracle(conn, ano_int, mes_int, barra_slot)
        finally:
            barra_slot.empty()

        st.session_state[cache_key] = {
            "cols": cols,
            "rows": rows,
            "mapa_folhas": mapa_folhas,
            "atualizado_em": pd.Timestamp.now().strftime("%d/%m/%Y %H:%M:%S"),
        }

    payload = st.session_state[cache_key]
    cols = payload["cols"]
    rows = payload["rows"]
    mapa_folhas = payload["mapa_folhas"]

    with col_info:
        st.caption(f"Dados em memória (última leitura da base de dados: {payload['atualizado_em']}). Filtros não reconsultam o Oracle.")

    cols_esperadas = [
        'ANO', 'MES', 'CPF', 'CPF_CHAVE', 'QTD_ID_PESSOA', 'ID_PESSOA',
        'IDS_PESSOA_LIC', 'MATRICULAS_FUNC', 'MATRICULAS_LIC',
        'DT_CADASTRO_LIC', 'DT_INICIO_LIC', 'DT_FIM_LIC', 'DT_PREV_RETORNO', 'DT_INTERRUPCAO',
        'DIAS_LICENCA', 'PROCESSOS_SEI',
        'FOLHA_LIC', 'COD_LIC', 'DESC_LIC', 'VL_LIC', 'VL_PAG_SEDUC',
        'VL_PAG_SEDUC_UNICO', 'QTD_LINHAS_PESSOA', 'FOLHAS_PAG', 'TP_CONCOM'
    ]
    df = pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols_esperadas)

    if df.empty:
        st.info("Nenhuma ocorrência de licença maternidade com concomitância encontrada para o período.")
        return

    cols_texto = (
        'CPF', 'CPF_CHAVE', 'ID_PESSOA', 'IDS_PESSOA_LIC',
        'MATRICULAS_FUNC', 'MATRICULAS_LIC',
        'DT_CADASTRO_LIC', 'DT_INICIO_LIC', 'DT_FIM_LIC', 'DT_PREV_RETORNO', 'DT_INTERRUPCAO',
        'PROCESSOS_SEI'
    )
    for col in cols_texto:
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].fillna("").astype(str).str.strip()

    if 'CPF_CHAVE' not in df.columns or (df['CPF_CHAVE'] == "").all():
        df['CPF_CHAVE'] = df['ID_PESSOA']

    df['CPF_FMT'] = df['CPF'].apply(_fmt_cpf)
    df['VIGENCIA_LIC'] = [
        _montar_vigencia(i, f) for i, f in zip(df['DT_INICIO_LIC'], df['DT_FIM_LIC'])
    ]
    df['QTD_ID_PESSOA'] = pd.to_numeric(df.get('QTD_ID_PESSOA', 1), errors='coerce').fillna(1).astype(int)
    df['DIAS_LICENCA'] = pd.to_numeric(df.get('DIAS_LICENCA', None), errors='coerce')

    for col in ['VL_LIC', 'VL_PAG_SEDUC', 'VL_PAG_SEDUC_UNICO']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

    df['QTD_LINHAS_PESSOA'] = pd.to_numeric(df['QTD_LINHAS_PESSOA'], errors='coerce').fillna(1).astype(int)
    df['DUPLICADO'] = df['QTD_LINHAS_PESSOA'] > 1
    df['SOMA_BASE'] = df['VL_LIC'] + df['VL_PAG_SEDUC_UNICO']

    df['FOLHA_LIC_DESC'] = df['FOLHA_LIC'].apply(
        lambda v: mapa_folhas.get(str(v).strip(), str(v))
    )
    df['FOLHAS_PAG_DESC'] = df['FOLHAS_PAG'].apply(
        lambda v: _formatar_folhas_pag(v, mapa_folhas)
    )

    f1, f2, f3 = st.columns([2, 2, 2])
    folhas_opts = sorted(df['FOLHA_LIC_DESC'].dropna().unique().tolist())
    tp_opts = sorted(df['TP_CONCOM'].dropna().unique().tolist())

    folhas_sel = f1.multiselect("FOLHA_LIC", folhas_opts, default=folhas_opts)
    tp_sel = f2.multiselect("TP_CONCOM", tp_opts, default=tp_opts)
    apenas_dup = f3.checkbox("Apenas CPF duplicado / múltiplas folhas", value=False)

    df_view = df[df['FOLHA_LIC_DESC'].isin(folhas_sel) & df['TP_CONCOM'].isin(tp_sel)].copy()
    if apenas_dup:
        df_view = df_view[df_view['DUPLICADO']]

    st.markdown('<div class="resumo-header">📊 CONSOLIDADO DA CHECAGEM — SEDUC</div>', unsafe_allow_html=True)

    total_lic = df_view['VL_LIC'].sum()
    total_pag_real = df_view['VL_PAG_SEDUC_UNICO'].sum()
    qtd_cpfs_unicos = int(df_view['CPF_CHAVE'].nunique())
    qtd_dup_cpf = int(df_view.loc[df_view['DUPLICADO'], 'CPF_CHAVE'].nunique())
    qtd_cpf_multi_id = int(df_view.loc[df_view['QTD_ID_PESSOA'] > 1, 'CPF_CHAVE'].nunique())
    qtd_interrupcao = int(df_view.loc[df_view['DT_INTERRUPCAO'] != "", 'CPF_CHAVE'].nunique())

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Linhas / CPFs", f"{len(df_view)} / {qtd_cpfs_unicos}")
    m2.metric("Total VL_LIC", _fmt_brl(total_lic))
    m3.metric("VL_PAG_SEDUC (real)", _fmt_brl(total_pag_real))
    m4.metric("CPFs em múltiplas linhas", qtd_dup_cpf)

    if qtd_dup_cpf > 0:
        st.caption(
            f"ℹ️ {qtd_dup_cpf} CPF(s) aparecem em mais de uma linha (folhas/matrículas distintas). "
            f"Na tabela abaixo, o valor real de outras rubricas (`VL_PAG_SEDUC (real)`) é lançado uma única vez por CPF "
            f"para evitar dupla contagem."
        )

    if qtd_cpf_multi_id > 0:
        st.info(
            f"Cadastro: {qtd_cpf_multi_id} CPF(s) possuem mais de um ID_PESSOA na SEDUC no recorte atual."
        )

    if qtd_interrupcao > 0:
        st.warning(
            f"Atenção: {qtd_interrupcao} CPF(s) possuem data de interrupção registada em FUNC_FREQ_LICENCA."
        )

    col_pop, col_csv = st.columns([0.35, 0.65])
    with col_pop:
        with st.popover("Ver Duplicidades / Concomitâncias Múltiplas"):
            df_dup = df_view[df_view['DUPLICADO']].sort_values(['CPF_CHAVE', 'FOLHA_LIC'])
            if not df_dup.empty:
                st.dataframe(
                    df_dup[[
                        'CPF_FMT', 'QTD_ID_PESSOA', 'ID_PESSOA', 'MATRICULAS_FUNC',
                        'MATRICULAS_LIC', 'DT_CADASTRO_LIC', 'VIGENCIA_LIC', 'DIAS_LICENCA', 'PROCESSOS_SEI',
                        'FOLHA_LIC_DESC', 'COD_LIC', 'VL_LIC', 'VL_PAG_SEDUC_UNICO', 'FOLHAS_PAG_DESC'
                    ]],
                    column_config={
                        'CPF_FMT': 'CPF',
                        'QTD_ID_PESSOA': 'Qtd IDs',
                        'ID_PESSOA': 'ID_PESSOA(s)',
                        'MATRICULAS_FUNC': 'MATRICULA (FUNC)',
                        'MATRICULAS_LIC': 'MATRICULA (LIC)',
                        'DT_CADASTRO_LIC': 'CADASTRO LICENÇA',
                        'VIGENCIA_LIC': 'VIGÊNCIA LICENÇA',
                        'DIAS_LICENCA': st.column_config.NumberColumn("Dias", format="%.0f"),
                        'PROCESSOS_SEI': 'PROCESSO SEI',
                        'FOLHA_LIC_DESC': 'FOLHA_LIC',
                        'VL_LIC': st.column_config.NumberColumn("VL_LIC", format="R$ %.2f"),
                        'VL_PAG_SEDUC_UNICO': st.column_config.NumberColumn("VL_PAG_SEDUC (real)", format="R$ %.2f"),
                        'FOLHAS_PAG_DESC': 'FOLHAS_PAG',
                    },
                    hide_index=True,
                    width="stretch"
                )
            else:
                st.success("Nenhum CPF repetido no recorte atual.")

    with col_csv:
        df_csv = df_view.drop(columns=['DUPLICADO', 'CPF_CHAVE'], errors='ignore').copy()
        df_csv['CPF'] = df_csv['CPF_FMT']
        df_csv['FOLHAS_PAG'] = df_csv['FOLHAS_PAG_DESC']
        csv_data = df_csv.drop(columns=['CPF_FMT', 'FOLHAS_PAG_DESC'], errors='ignore').to_csv(
            index=False, sep=';', decimal=','
        ).encode('utf-8-sig')
        st.download_button(
            label="📥 Exportar CSV (pt-BR)",
            data=csv_data,
            file_name=f"checagem_maternidade_seduc_{ano_int}_{mes_int:02d}.csv",
            mime="text/csv"
        )

    st.dataframe(
        df_view[[
            'CPF_FMT', 'QTD_ID_PESSOA', 'ID_PESSOA', 'MATRICULAS_FUNC', 'MATRICULAS_LIC',
            'DT_CADASTRO_LIC', 'VIGENCIA_LIC', 'DIAS_LICENCA', 'DT_PREV_RETORNO', 'DT_INTERRUPCAO', 'PROCESSOS_SEI',
            'FOLHA_LIC_DESC', 'COD_LIC', 'DESC_LIC',
            'VL_LIC', 'VL_PAG_SEDUC_UNICO',
            'QTD_LINHAS_PESSOA', 'TP_CONCOM', 'FOLHAS_PAG_DESC'
        ]],
        column_config={
            'CPF_FMT': st.column_config.TextColumn("CPF"),
            'QTD_ID_PESSOA': st.column_config.NumberColumn("Qtd IDs"),
            'ID_PESSOA': st.column_config.TextColumn("ID_PESSOA(s)"),
            'MATRICULAS_FUNC': st.column_config.TextColumn("MATRICULA (FUNC)"),
            'MATRICULAS_LIC': st.column_config.TextColumn("MATRICULA (LIC)"),
            'DT_CADASTRO_LIC': st.column_config.TextColumn("Cadastro Licença"),
            'VIGENCIA_LIC': st.column_config.TextColumn("VIGÊNCIA LICENÇA"),
            'DIAS_LICENCA': st.column_config.NumberColumn("Dias", format="%.0f"),
            'DT_PREV_RETORNO': st.column_config.TextColumn("Retorno Prev."),
            'DT_INTERRUPCAO': st.column_config.TextColumn("Interrupção"),
            'PROCESSOS_SEI': st.column_config.TextColumn("PROCESSO SEI"),
            'FOLHA_LIC_DESC': st.column_config.TextColumn("FOLHA_LIC"),
            'VL_LIC': st.column_config.NumberColumn("VL_LIC", format="R$ %.2f"),
            'VL_PAG_SEDUC_UNICO': st.column_config.NumberColumn("VL_PAG_SEDUC (real)", format="R$ %.2f"),
            'QTD_LINHAS_PESSOA': st.column_config.NumberColumn("Qtd Linhas"),
            'FOLHAS_PAG_DESC': st.column_config.TextColumn("FOLHAS_PAG"),
        },
        hide_index=True,
        width="stretch"
    )

