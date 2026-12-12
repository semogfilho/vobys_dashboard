# -*- coding: utf-8 -*-
import pandas as pd
import streamlit as st

RUBRICAS_ADIANT_13 = (
    551160,
    50802,
    164,
    244,
    260,
    273,
    1001181,
    1553406,
    1553407,
    1553408,
    1556345,
    1556889,
    50108,
    432,
    434,
    436,
    439,
)
RUBRICAS_GRAT_13 = (1553306, 1000060, 1553409, 163, 243, 259, 272)


def formatar_moeda_br(val):
    if pd.isna(val) or val is None:
        return "R$ 0,00"
    try:
        val_float = float(val)
        return (
            f"R$ {val_float:,.2f}".replace(",", "v")
            .replace(".", ",")
            .replace("v", ".")
        )
    except Exception:
        return "R$ 0,00"


@st.cache_data(show_spinner=False)
def _carregar_orgaos_cached(_conn):
    """Carrega órgãos disponíveis para o filtro (Todos + órgão específico)."""
    query = """
        SELECT
            e.id_empresa,
            e.sigla AS descricao_orgao
        FROM sw_publico.empresa e
        WHERE e.sigla IS NOT NULL
        ORDER BY 2
    """
    df = pd.read_sql(query, _conn)
    df.columns = [c.lower() for c in df.columns]
    return df


def carregar_orgaos(conn):
    try:
        return _carregar_orgaos_cached(conn)
    except Exception as e:
        st.error(f"Erro ao carregar órgãos: {e}")
        return pd.DataFrame(columns=["id_empresa", "descricao_orgao"])


def _consultar_schema_ficha(conn, schema_sw, sigla_orgao, ano):
    """
    Consolida elegíveis a partir das folhas ocorridas no ano (1000000 Ordinária,
    1000001 Suplementar), cruza com FOLHA_FUNC / SW_PUBLICO.pessoa / pessoa_doc_cpf
    e soma:
- valor_do_adiantamento_13 (folha 1000002 ou rubricas de adiantamento/antecipação no ano)
- valor_gratificacao_13 (folha 1000003 ou rubricas de gratificação natalina)
    """
    data_ref = f"{int(ano)}-12-31"
    rubricas_adiant_sql = ", ".join(str(r) for r in RUBRICAS_ADIANT_13)
    rubricas_grat_sql = ", ".join(str(r) for r in RUBRICAS_GRAT_13)

    query = f"""
        WITH base_ano AS (
            SELECT
                fff.id_funcionario,
                COUNT(DISTINCT CASE
                    WHEN f.id_tipo_folha IN (1000000, 1000001) THEN f.mes
                END) AS meses_com_folha,
                COUNT(DISTINCT CASE
                    WHEN f.id_tipo_folha IN (1000000, 1000001) THEN f.mes
                END) AS avos_direito,
                COUNT(DISTINCT CASE
                    WHEN f.id_tipo_folha IN (1000000, 1000001) THEN f.id_folha
                END) AS qtd_folhas,
                SUM(CASE
                    WHEN f.id_tipo_folha IN (1000000, 1000001)
                     AND fff.ind_tipo = 'R'
                    THEN COALESCE(fff.valor_calculado, 0)
                    ELSE 0
                END) AS total_calculado_ano,
                SUM(CASE
                    WHEN (
                        f.id_tipo_folha = 1000002
                        OR fff.id_rubrica IN ({rubricas_adiant_sql})
                    )
                     AND COALESCE(fff.ind_tipo, 'X') <> 'D'
                    THEN COALESCE(fff.valor_calculado, 0)
                    ELSE 0
                END) AS valor_do_adiantamento_13,
                SUM(CASE
                    WHEN (
                        f.id_tipo_folha = 1000003
                        OR fff.id_rubrica IN ({rubricas_grat_sql})
                    )
                     AND COALESCE(fff.ind_tipo, 'X') <> 'D'
                    THEN COALESCE(fff.valor_calculado, 0)
                    ELSE 0
                END) AS valor_gratificacao_13
            FROM {schema_sw}.FOLHA f
            INNER JOIN {schema_sw}.FOLHA_FICHA_FINANCEIRA fff
                ON fff.id_folha = f.id_folha
            WHERE f.ano = :ano
              AND f.id_tipo_folha IN (1000000, 1000001, 1000002, 1000003)
              AND fff.id_funcionario IS NOT NULL
            GROUP BY
                fff.id_funcionario
        ),
        cpfs_vigentes AS (
            SELECT id_pessoa, cpf_pessoa
            FROM (
                SELECT
                    id_pessoa,
                    cpf_pessoa,
                    ROW_NUMBER() OVER (
                        PARTITION BY id_pessoa
                        ORDER BY data_cadastro DESC
                    ) AS rn
                FROM SW_PUBLICO.pessoa_doc_cpf
                WHERE data_baixa IS NULL
                   OR data_baixa >= LAST_DAY(TO_DATE(:data_referencia, 'YYYY-MM-DD'))
            )
            WHERE rn = 1
        ),
        dados_func AS (
            SELECT
                ff.id_funcionario,
                MAX(COALESCE(NULLIF(ff.matr_dependente, '0'), ff.matr_servidor, ff.cod_institucional)) AS matricula,
                MAX(p.nome) AS nome,
                MAX(doc.cpf_pessoa) AS cpf,
                MAX(
                    CASE
                        WHEN p.data_nascimento IS NOT NULL
                            THEN TO_CHAR(p.data_nascimento, 'MM')
                    END
                ) AS mes_nascimento,
                MAX(ff.nome_lotacao) AS lotacao
            FROM {schema_sw}.FOLHA_FUNC ff
            LEFT JOIN SW_PUBLICO.pessoa p
                ON p.id_pessoa = COALESCE(NULLIF(ff.id_pessoa_dependente, 0), ff.id_pessoa_funcionario)
            LEFT JOIN cpfs_vigentes doc
                ON doc.id_pessoa = p.id_pessoa
            GROUP BY
                ff.id_funcionario
        )
        SELECT
            :sigla_orgao AS orgao,
            b.id_funcionario,
            df.matricula,
            df.cpf,
            df.nome,
            df.mes_nascimento,
            df.lotacao,
            b.meses_com_folha,
            b.avos_direito,
            b.qtd_folhas,
            b.total_calculado_ano,
            b.valor_do_adiantamento_13,
            b.valor_gratificacao_13,
            CASE
                WHEN b.meses_com_folha = 0 AND (b.valor_do_adiantamento_13 > 0 OR b.valor_gratificacao_13 > 0)
                    THEN '13º SEM FOLHA BASE NO ANO'
                WHEN b.valor_gratificacao_13 > 0 AND b.valor_do_adiantamento_13 > 0
                    THEN 'COM ADIANTAMENTO E 13º'
                WHEN b.valor_gratificacao_13 > 0
                    THEN 'COM 13º (SEM ADIANT.)'
                WHEN b.valor_do_adiantamento_13 > 0
                    THEN 'SÓ ADIANTAMENTO (PENDENTE 13º)'
                ELSE
                    'SEM 13º NO BANCO'
            END AS status_13
        FROM base_ano b
        LEFT JOIN dados_func df
            ON df.id_funcionario = b.id_funcionario
        WHERE b.meses_com_folha > 0
           OR b.valor_do_adiantamento_13 > 0
           OR b.valor_gratificacao_13 > 0
        ORDER BY
            df.nome NULLS LAST,
            b.id_funcionario
    """
    df = pd.read_sql(
        query,
        conn,
        params={
            "ano": int(ano),
            "sigla_orgao": sigla_orgao,
            "data_referencia": data_ref,
        },
    )
    df.columns = [c.lower() for c in df.columns]
    return df


def carregar_elegiveis_13(conn, ano, df_orgaos, id_empresa_sel=None):
    """
    Consolida quem tem direito ao 13º a partir das folhas ocorridas no ano
    para o órgão selecionado ou para TODOS os órgãos.
    """
    if df_orgaos.empty:
        return pd.DataFrame()

    if id_empresa_sel is not None:
        alvos = df_orgaos[df_orgaos["id_empresa"] == id_empresa_sel]
    else:
        alvos = df_orgaos

    resultados = []
    erros = []

    for _, row in alvos.iterrows():
        sigla = str(row["descricao_orgao"]).strip()
        schema_sw = f"SW_{sigla.replace('-', '_').replace(' ', '_')}"
        try:
            df_org = _consultar_schema_ficha(conn, schema_sw, sigla, ano)
            if not df_org.empty:
                resultados.append(df_org)
        except Exception as e:
            erros.append(f"{schema_sw}: {e}")

    if erros and id_empresa_sel is not None:
        st.error(f"Erro ao consultar {erros[0]}")
    elif erros and len(erros) <= 5:
        st.warning("Alguns schemas não puderam ser consultados: " + " | ".join(erros))

    if not resultados:
        return pd.DataFrame()

    return pd.concat(resultados, ignore_index=True)


def render(conn, ano=None, mes=None, meses_lista=None, *args, **kwargs):
    if ano is None:
        ano = st.session_state.get("ano_selecionado", st.session_state.get("ano", 2026))

    st.markdown(
        """
        <style>
            .block-container {
                padding-top: 3.5rem !important;
                padding-bottom: 1rem !important;
            }
            h1 {
                margin-top: 0rem !important;
                padding-bottom: 0.2rem !important;
                font-size: 1.8rem !important;
            }
            hr {
                margin: 0.4rem 0 !important;
            }
            div[data-testid="stMetricValue"] {
                font-size: 1.35rem !important;
            }
            div[data-testid="stButton"] > button {
                margin-top: 1.72rem;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title(f"🎄 Validação da Gratificação Natalina / 13º ({ano})")

    df_orgaos = carregar_orgaos(conn)
    opcoes_orgao = ["TODOS"]
    mapa_orgaos = {"TODOS": None}
    indice_padrao_sasc = 0

    for _, row in df_orgaos.iterrows():
        sigla_limpa = str(row["descricao_orgao"]).strip()
        rotulo = f"{sigla_limpa} ({row['id_empresa']})"
        opcoes_orgao.append(rotulo)
        mapa_orgaos[rotulo] = row["id_empresa"]
        if sigla_limpa.upper() == "SASC" or int(row["id_empresa"]) == 46:
            indice_padrao_sasc = len(opcoes_orgao) - 1

    col_orgao, col_status, col_btn = st.columns([2.2, 2.2, 1.2])
    orgao_sel = col_orgao.selectbox(
        "Órgão:",
        options=opcoes_orgao,
        index=indice_padrao_sasc,
        key="validacao_13_orgao_sel",
    )
    id_empresa_sel = mapa_orgaos.get(orgao_sel)

    chave_filtro_atual = (int(ano), id_empresa_sel)
    st.session_state.setdefault("validacao_13_df", None)
    st.session_state.setdefault("validacao_13_chave", None)

    clicar_atualizar = col_btn.button(
        "🔄 Atualizar",
        type="primary",
        use_container_width=True,
        key="validacao_13_btn_atualizar",
    )

    if clicar_atualizar:
        with st.spinner(f"Consultando fichas financeiras e 13º do ano {ano} ({orgao_sel})..."):
            st.session_state["validacao_13_df"] = carregar_elegiveis_13(
                conn,
                ano,
                df_orgaos,
                id_empresa_sel=id_empresa_sel,
            )
            st.session_state["validacao_13_chave"] = chave_filtro_atual

    st.divider()

    df_13 = st.session_state["validacao_13_df"]
    chave_carregada = st.session_state["validacao_13_chave"]

    if df_13 is None:
        st.info(
            f"Selecione o órgão (**{orgao_sel}**, inclusive **TODOS**) ou ajuste o ano e clique em **Atualizar** para executar a consulta."
        )
        return

    if chave_carregada != chave_filtro_atual:
        st.warning(
            f"O filtro atual (**{orgao_sel}** / **{ano}**) difere dos dados carregados anteriormente. Clique em **Atualizar** para consultar com o filtro selecionado."
        )
        return

    if df_13.empty:
        st.info("Nenhum registro encontrado nas folhas do ano para o filtro selecionado.")
        return

    status_opcoes = sorted(df_13["status_13"].dropna().unique().tolist())
    status_sel = col_status.multiselect(
        "Situação do 13º:",
        options=status_opcoes,
        default=[],
        placeholder="Todas as situações",
        key="validacao_13_status_sel",
    )

    df_exibir = df_13.copy()
    if status_sel:
        df_exibir = df_exibir[df_exibir["status_13"].isin(status_sel)]

    m1, m2, m3, m4 = st.columns([1.2, 1.5, 2, 2])
    m1.metric("Ano", str(ano))
    m2.metric("Elegíveis Listados", len(df_exibir))
    m3.metric("Total Adiantamento 13º", formatar_moeda_br(df_exibir["valor_do_adiantamento_13"].sum()))
    m4.metric("Total Gratificação 13º", formatar_moeda_br(df_exibir["valor_gratificacao_13"].sum()))

    st.divider()

    if df_exibir.empty:
        st.info("Nenhum registro encontrado para a situação selecionada.")
        return

    st.dataframe(
        df_exibir,
        use_container_width=True,
        hide_index=True,
        column_config={
            "id_funcionario": st.column_config.NumberColumn("ID Funcionário", format="%d"),
            "mes_nascimento": st.column_config.TextColumn("Mês Nasc."),
            "meses_com_folha": st.column_config.NumberColumn("Meses c/ Folha", format="%d"),
            "avos_direito": st.column_config.NumberColumn("Avos Direito", format="%d"),
            "qtd_folhas": st.column_config.NumberColumn("Qtd. Folhas", format="%d"),
            "total_calculado_ano": st.column_config.NumberColumn("Total Calculado Ano (R$)", format="R$ %.2f"),
            "valor_do_adiantamento_13": st.column_config.NumberColumn("Adiantamento 13º (R$)", format="R$ %.2f"),
            "valor_gratificacao_13": st.column_config.NumberColumn("Gratificação 13º (R$)", format="R$ %.2f"),
        },
    )

