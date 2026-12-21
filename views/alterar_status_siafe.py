# -*- coding: utf-8 -*-
import pandas as pd
import streamlit as st

BASE_URL_SIAPE = (
    "https://siape.sead.pi.gov.br/adm/sead/gerencial/gerencial/"
    "integracao-sistema-financeiro-siafe/informacoes-a-transmitir/"
    "evento-transmissao/{id_evento}/alterar"
)

STATUS_DESTINO_OPCOES = {
    "Transmitido": "T",
    "Pendente": "P",
    "Aberto": "A",
    "Erro": "E",
    "Inconsistente de Cadastro": "I",
    "Outras Inconsistências": "O",
    "Validado": "V",
    "Fechado": "F",
    "Excluído": "X",
}

MAPEAMENTO_TIPOS = {
    "V1": "COLABORADOR",
    "V2": "CREDITO",
    "V3": "ORÇAMENTÁRIO",
    "V4": "PATRONAL",
}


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


def _buscar_erros_siafe(conn, ano, mes, filtrar_periodo=True):
    where_periodo = f" AND {_condicao_mes_siafe(ano, mes)}" if filtrar_periodo else ""

    sql = f"""
        SELECT
            sei.ID_SIAFE_EVENTO_INTEGRACAO AS ID_EVENTO,
            sei.CHAVE_FOLHA,
            sei.RECIBO,
            sei.IND_TIPO_REQUISICAO AS TIPO_REQ,
            sei.STATUS_VOBYS,
            sei.ANO,
            sei.MES,
            (
                SELECT LISTAGG(soe.DESCRICAO, ' | ') WITHIN GROUP (ORDER BY soe.ID_SIAFE_OCORRENCIA_EVENTO)
                FROM sw_publico.Siafe_Ocorrencia_Evento soe
                WHERE soe.id_siafe_evento_integracao = sei.id_siafe_evento_integracao
            ) AS MOTIVO_ERRO
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO sei
        WHERE UPPER(TRIM(sei.STATUS_VOBYS)) = 'E'
          {where_periodo}
        ORDER BY sei.ID_SIAFE_EVENTO_INTEGRACAO DESC
    """

    cur = conn.cursor()
    try:
        cur.execute(sql)
        cols = [c[0].upper() for c in cur.description]
        rows = cur.fetchall()
        return pd.DataFrame(rows, columns=cols)
    finally:
        cur.close()


def render(conn, ano, mes, sub_opcao=None):
    st.markdown(
        """
        <style>
            .block-container { padding-top: 1rem !important; padding-bottom: 1rem !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title(".. Alterar Status SIAFE (Erro → Destino)")
    st.caption(
        "Lista os registros com **STATUS_VOBYS = 'E' (ERRO)**, define o **Status destino** "
        "e monta os links diretos `/alterar` no SIAPE."
    )

    if conn is None:
        st.error("Conexão com o banco Oracle indisponível.")
        return

    col_dest, col_per, col_tipo, col_btn = st.columns([1.5, 1.2, 1.3, 0.8])

    with col_dest:
        opcoes_rotulo = list(STATUS_DESTINO_OPCOES.keys())
        status_destino_label = st.selectbox(
            "Alterar itens para qual STATUS?",
            options=opcoes_rotulo,
            index=opcoes_rotulo.index("Transmitido"),
            key="siafe_status_destino_label",
        )
        codigo_destino = STATUS_DESTINO_OPCOES[status_destino_label]

    with col_per:
        filtrar_periodo = st.checkbox(
            f"Filtrar {int(mes):02d}/{int(ano)}",
            value=True,
            key="siafe_filtrar_periodo",
        )

    with col_tipo:
        tipo_filtro = st.selectbox(
            "Tipo Requisição",
            options=["TODOS", "COLABORADOR", "CREDITO", "ORÇAMENTÁRIO", "PATRONAL"],
            index=0,
            key="siafe_tipo_filtro",
        )

    with col_btn:
        st.markdown("<div style='height: 1.6rem;'></div>", unsafe_allow_html=True)
        if st.button("🔄 Atualizar", width="stretch", key="siafe_btn_atualizar"):
            st.cache_data.clear()
            st.rerun()

    try:
        df = _buscar_erros_siafe(conn, ano, mes, filtrar_periodo=filtrar_periodo)
    except Exception as e:
        st.error(f"Erro ao consultar registros em ERRO: {e}")
        return

    if df.empty:
        st.info("Nenhum registro com status **ERRO** encontrado para o filtro selecionado.")
        return

    df["TIPO_REQ"] = (
        df["TIPO_REQ"]
        .astype(str)
        .str.strip()
        .str.upper()
        .map(MAPEAMENTO_TIPOS)
        .fillna(df["TIPO_REQ"])
    )

    if tipo_filtro != "TODOS":
        df = df[df["TIPO_REQ"] == tipo_filtro].copy()

    total_erro = len(df)

    m1, m2, m3 = st.columns(3)
    with m1:
        st.metric("Quantidade com Status ERRO", total_erro)
    with m2:
        st.metric("Status Destino Selecionado", f"{status_destino_label} ({codigo_destino})")
    with m3:
        st.metric("Período", f"{int(mes):02d}/{int(ano)}" if filtrar_periodo else "Todos")

    if total_erro == 0:
        st.info("Nenhum registro restante após aplicar o filtro de Tipo Requisição.")
        return

    df_grid = df.copy()
    df_grid["STATUS_ATUAL"] = "ERRO (E)"
    df_grid["STATUS_DESTINO"] = f"{status_destino_label} ({codigo_destino})"
    df_grid["LINK_ALTERAR"] = df_grid["ID_EVENTO"].apply(
        lambda x: BASE_URL_SIAPE.format(id_evento=str(int(x))) if pd.notna(x) else None
    )

    colunas_grid = [
        "ID_EVENTO",
        "STATUS_ATUAL",
        "STATUS_DESTINO",
        "TIPO_REQ",
        "CHAVE_FOLHA",
        "RECIBO",
        "ANO",
        "MES",
        "MOTIVO_ERRO",
        "LINK_ALTERAR",
    ]

    st.dataframe(
        df_grid[colunas_grid],
        width="stretch",
        hide_index=True,
        column_config={
            "ID_EVENTO": st.column_config.NumberColumn("ID EVENTO", format="%d"),
            "STATUS_ATUAL": st.column_config.TextColumn("STATUS ATUAL"),
            "STATUS_DESTINO": st.column_config.TextColumn("STATUS DESTINO"),
            "TIPO_REQ": st.column_config.TextColumn("TIPO REQUISIÇÃO"),
            "CHAVE_FOLHA": st.column_config.TextColumn("CHAVE FOLHA"),
            "RECIBO": st.column_config.TextColumn("RECIBO"),
            "ANO": st.column_config.NumberColumn("ANO", format="%d"),
            "MES": st.column_config.NumberColumn("MÊS", format="%d"),
            "MOTIVO_ERRO": st.column_config.TextColumn("MOTIVO DO ERRO"),
            "LINK_ALTERAR": st.column_config.LinkColumn(
                "LINK SIAPE",
                display_text=r"evento-transmissao/(\d+)/alterar",
            ),
        },
    )

