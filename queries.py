# -*- coding: utf-8 -*-

def get_query_detalhe_erros(ano, mes):
    """
    Retorna a query corrigida utilizando os aliases certos (si.RECIBO e si.IND_TIPO_REQUISICAO)
    para evitar o erro ORA-00904.
    """
    query = f"""
        WITH UltimasOcorrencias AS (
            SELECT 
                o.ID_SIAFE_EVENTO_INTEGRACAO, 
                o.ID_SIAFE_OCORRENCIA_EVENTO, 
                ROW_NUMBER() OVER ( 
                    PARTITION BY o.ID_SIAFE_EVENTO_INTEGRACAO 
                    ORDER BY o.ID_SIAFE_OCORRENCIA_EVENTO DESC 
                ) as rn, 
                o.descricao 
            FROM SW_PUBLICO.SIAFE_OCORRENCIA_EVENTO o 
        ) 
        SELECT 
            'https://siape.sead.pi.gov.br/adm/sead/gerencial/gerencial/integracao-sistema-financeiro-siafe/informacoes-a-transmitir/evento-transmissao/' || si.ID_SIAFE_EVENTO_INTEGRACAO || '/alterar' AS LINK_EVENTO, 
            si.IND_TIPO_REQUISICAO AS TIPO_REQ, -- Adicionado para o Streamlit mapear (V1, V2...)
            si.RECIBO AS NUM_RECIBO,             -- Corrigido de o.recibo para si.recibo
            uo.descricao AS DESCRICAO 
            ,CODIGO_SEFAZ	
            ,TIPO_ARQUIVO
            ,CODIGO_RELATORIO	
            ,DATA_PROCESSAMENTO	

        FROM SW_PUBLICO.SIAFE_EVENTO_INTEGRACAO si 
        LEFT JOIN UltimasOcorrencias uo 
          ON si.ID_SIAFE_EVENTO_INTEGRACAO = uo.ID_SIAFE_EVENTO_INTEGRACAO 
         AND uo.rn = 1 
        WHERE si.ANO = {ano} 
          AND si.MES = {int(mes)} 
          AND si.STATUS_VOBYS in ('X', 'E')
          --AND si.STATUS_VOBYS in ('E')
        ORDER BY si.ID_SIAFE_EVENTO_INTEGRACAO DESC
    """
    return query

def get_query_auditoria_desvios(ano, mes):
    query = f"""
    SELECT
        si.ANO,
        si.MES,si.id_siafe_evento_integracao,
        si.codigo_sefaz,
        si.CHAVE_FOLHA,
        si.DATA_CADASTRO,
        si.DATA_PROCESSAMENTO,
        si.RECIBO,
        si.TIPO_ARQUIVO,
        pr.DATA_inicio AS DATA_INICIO_PROCESSO,
        -- ... (mantenha os CASEs de STATUS e TIPO_REQUISICAO como estão)
        CASE
            WHEN si.STATUS_VOBYS = 'P' THEN 'PENDENTE'
            WHEN si.STATUS_VOBYS = 'T' THEN 'TRANSMITIDO'
            WHEN si.STATUS_VOBYS = 'A' THEN 'ABERTO'
            WHEN si.STATUS_VOBYS = 'F' THEN 'FECHADO'
            WHEN si.STATUS_VOBYS = 'I' THEN 'INCONSISTENCIA DE CADASTRO'
            WHEN si.STATUS_VOBYS = 'O' THEN 'OUTRAS INCONSISTENCIAS'
            WHEN si.STATUS_VOBYS = 'E' THEN 'ERRO'
            ELSE 'ABERTO'
        --END AS STATUS, STATUS_VOBYS,
        END AS STATUS_VOBYS,
        CASE
            WHEN si.IND_TIPO_REQUISICAO = 'V1' THEN 'COLABORADOR'
            WHEN si.IND_TIPO_REQUISICAO = 'V2' THEN 'CREDITO'
            WHEN si.IND_TIPO_REQUISICAO = 'V3' THEN 'ORCAMENTARIO'
            WHEN si.IND_TIPO_REQUISICAO = 'V4' THEN 'PATRONAL'
            ELSE si.IND_TIPO_REQUISICAO
        END AS IND_TIPO_REQUISICAO
    FROM sw_publico.SIAFE_EVENTO_INTEGRACAO si
    INNER JOIN sw_seadprevpi.siafe_proc_inf_trans it 
        ON INSTR(',' || it.ids || ',', ',' || si.ID_SIAFE_EVENTO_INTEGRACAO || ',') > 0
    INNER JOIN SW_SEADPREVPI.PROCESSO pr 
        ON pr.ID_PROCESSO = it.ID_PROCESSO
    WHERE si.STATUS_VOBYS IS NOT NULL
    -- Regra original de desvio
    AND TO_NUMBER(TO_CHAR(pr.DATA_INICIO, 'YYYYMM')) > TO_NUMBER(TO_CHAR(si.DATA_CADASTRO, 'YYYYMM'))
    AND TO_NUMBER(TO_CHAR(pr.DATA_inicio, 'YYYYMM')) = TO_NUMBER({ano} || LPAD({mes}, 2, '0'))
    -- NOVA REGRA: Exclui suplementares (ID 1000001) processadas no mês seguinte ao cadastro
    AND NOT (si.ID_TIPO_FOLHA = 1000001 
             AND TO_NUMBER(TO_CHAR(pr.DATA_INICIO, 'YYYYMM')) = TO_NUMBER(TO_CHAR(si.DATA_CADASTRO, 'YYYYMM')) + 1)
    ORDER BY pr.DATA_INICIO DESC
    """
    return query

def get_query_status_siafe(ano, mes):
    """
    Retorna a matriz pivotada de status simplificada com ROLLUP usando agregação condicional.
    Converte o mês para inteiro para garantir compatibilidade se armazenado como NUMBER.
    """
    mes_numerico = int(mes)

    query = f"""
    SELECT
        CASE WHEN GROUPING(STATUS_DESC) = 1 THEN 'TOTAL GERAL' ELSE STATUS_DESC END AS STATUS,
        COUNT(DECODE(IND_TIPO_REQUISICAO, 'V1', 1)) AS COL,
        COUNT(DECODE(IND_TIPO_REQUISICAO, 'V2', 1)) AS CRE,
        COUNT(DECODE(IND_TIPO_REQUISICAO, 'V3', 1)) AS ORC,
        COUNT(DECODE(IND_TIPO_REQUISICAO, 'V4', 1)) AS PATR,
        COUNT(CASE WHEN IND_TIPO_REQUISICAO IN ('V1','V2','V3','V4') THEN 1 END) AS TOTAL
    FROM (
        SELECT 
            DECODE(STATUS_VOBYS, 'P','PENDENTE', 'T','TRANSMITIDO', 'A','ABERTO', 'F','FECHADO', 
                                 'I','INCONSISTENCIA DE CADASTRO', 'O','OUTRAS INCONSISTENCIA', 
                                 'E','ERRO', STATUS_VOBYS) AS STATUS_DESC,
            IND_TIPO_REQUISICAO
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO
        WHERE mes = {mes_numerico} AND ano = {ano}
    )
    GROUP BY ROLLUP(STATUS_DESC)
    ORDER BY GROUPING(STATUS_DESC), STATUS_DESC
    """
    return query


def get_query_folha_fechada(ano, mes):
    """
    Retorna a consulta de validação de folhas fechadas para o período informado.
    """
    periodo = f"{mes}/{ano}"
    query = f"""
    SELECT
        COD_ORGAO,
        DESC_ORGAO,
        STATUS_FECHAMENTO,
        DATA_ALTERACAO
    FROM sw_publico.SIAFE_CONTROLE_FOLHA
    WHERE TO_CHAR(DATA_COMPETENCIA, 'MM/YYYY') = '{periodo}'
    ORDER BY COD_ORGAO
    """
    return query


def get_listas_schemas_responsaveis():
    """
    Retorna as listas de alocação de schemas dos órgãos (SW_) 
    divididas de forma organizada por responsável.
    """
    schemas_jose = [
        'SW_ADAPI', 'SW_ADH', 'SW_BEP', 'SW_CBMPI', 'SW_CCOM', 
        'SW_CENDROGAS', 'SW_COFIR', 'SW_FAPEPI', 'SW_FUESPI', 
        'SW_FUPIP', 'SW_IASPI', 'SW_IDEPI', 'SW_INTERPI', 
        'SW_SEAGRO', 'SW_SURPI', 'SW_TVANTARES'
    ]
    
    schemas_pedro = [
        'SW_SEINFRA', 'SW_SAF', 'SW_COJUV', 'SW_CDTER', 'SW_SEMINPER', 
        'SW_SETRANS', 'SW_AGESPISA', 'SW_SEGOV', 'SW_SEPLAN', 'SW_PGEPI', 
        'SW_PMPI', 'SW_SEFAZPI', 'SW_DER', 'SW_VICEGOV', 'SW_JUCEPI', 'SW_SEDET'
    ]
    
    # Escopo mapeado do Armando
    schemas_armando = ['SW_FUNPREV', 'SW_SSPPI', 'SW_SESAPI', 'SW_SEDUC']
    
    # Órgãos alocados para o Deividy
    schemas_deividy = [
        'SW_SECESP', 'SW_SECULT', 'SW_SETRE', 'SW_DETRAN', 'SW_SEMAR', 
        'SW_SASC', 'SW_IMEPI', 'SW_SEJUSPI', 'SW_SEADPREVPI'
    ]
    
    # Órgãos alocados para a Sarah
    schemas_sarah = [
        'SW_AGRESP', 'SW_SECMULHERES', 'SW_SERES', 'SW_DEFCIVIL', 
        'SW_SECID', 'SW_SEID', 'SW_SETUR', 'SW_SADA', 
        'SW_GAMIL', 'SW_GMG', 'SW_METRO', 'SW_EMGERPI_CORESA', 'SW_EMGERPI_EMATER', 
        'SW_EMGERPI_COMEPI', 'SW_EMGERPI_COMDEPI', 'SW_EMGERPI_COHAB', 'SW_EMGERPI_PRODEPI', 
        'SW_EMGERPI_CEASA', 'SW_EMGERPI_PIEMTUR', 'SW_EMGERPI_ETELPI_FUNART', 'SW_EMGERPI_CIDAPI', 
        'SW_EMGERPI_CODIPI', 'SW_EMGERPI', 'SW_SIA'
    ]
    
    # Retorna as 5 listas mantendo a compatibilidade sequencial (tupla)
    return schemas_jose, schemas_pedro, schemas_armando, schemas_deividy, schemas_sarah


# --- QUERIES ESTÁTICAS ---

QUERY_RESPONSAVEIS = """
SELECT
    'ADMIN' AS RESPONSAVEL,
    ID_SIAFE_EVENTO_INTEGRACAO AS ID
FROM sw_publico.SIAFE_EVENTO_INTEGRACAO
WHERE DATA_CADASTRO >= TRUNC(SYSDATE, 'YEAR')
"""

QUERY_LISTAR_ORGAOS = """
SELECT
    COD_ORGAO,
    SIGLA_ORGAO,
    DESC_ORGAO
FROM sw_publico.SIAFE_ORGAO
WHERE IND_ATIVO = 'S'
ORDER BY COD_ORGAO
"""
GET_SIGLAS_EMPRESA = """
   -- SELECT 
   --     NVL(e.ORGAO_SIAFI, t.codigo) AS Cod_Sefaz, 
   --     COALESCE(e.SIGLA, t.nome) AS Sigla
   -- FROM sw_publico.empresa e
   -- FULL OUTER JOIN josegomes.tb_use_sefaz t ON e.ORGAO_SIAFI = t.codigo
    SELECT 
    Cod_Sefaz,
    MAX(Sigla) AS Sigla -- Pega uma sigla válida caso haja divergência entre as tabelas
FROM (
    SELECT
        NVL(e.ORGAO_SIAFI, t.codigo) AS Cod_Sefaz,
        COALESCE(e.SIGLA, t.nome) AS Sigla
    FROM sw_publico.empresa e
    FULL OUTER JOIN josegomes.tb_use_sefaz t ON e.ORGAO_SIAFI = t.codigo
)
WHERE Cod_Sefaz IS NOT NULL
GROUP BY Cod_Sefaz
"""
# -*- coding: utf-8 -*-
# -*- coding: utf-8 -*-

def get_query_json_patronal_emgerpi(ano, mes, codigo_externo=None):
    """
    Retorna a query SQL corrigida para gerar o JSON Patronal EMGERPI (V4) 
    agrupada por evento, garantindo o ID, o status completo mapeado e o JSON independente.
    """
    filtro_ext = ""
    if codigo_externo:
        # Se desejar filtrar opcionalmente na query pelo codigo_externo via JSON_TABLE
        pass

    return f"""
        WITH base_limpa AS (
            SELECT
                sei.id_siafe_evento_integracao,
                sei.codigo_sefaz,
                sei.status_vobys,
                SUBSTR(
                    UTL_RAW.CAST_TO_VARCHAR2(seip.json),
                    INSTR(UTL_RAW.CAST_TO_VARCHAR2(seip.json), '{{'),
                    INSTR(UTL_RAW.CAST_TO_VARCHAR2(seip.json), '}}', -1) - INSTR(UTL_RAW.CAST_TO_VARCHAR2(seip.json), '{{') + 1
                ) AS json_valido
            FROM SW_PUBLICO.SIAFE_EVENTO_INTEGRACAO sei
            INNER JOIN SW_PUBLICO.Siafe_Evento_Integ_Payload seip
                ON seip.id_siafe_evento_integracao = sei.id_siafe_evento_integracao
            WHERE sei.id_empresa IN (
                    SELECT e.id_empresa 
                    FROM SW_PUBLICO.EMPRESA e 
                    WHERE e.cnpj = '06.643.068/0001-75'
                )
              AND sei.ano = {ano}
              AND sei.mes = {int(mes)}
              AND sei.ind_tipo_requisicao = 'V4'
        )
        SELECT
            b.id_siafe_evento_integracao AS ID_ORIGEM,
            DECODE(b.status_vobys, 
                'P', 'PENDENTE', 
                'T', 'TRANSMITIDO', 
                'A', 'ABERTO', 
                'F', 'FECHADO', 
                'I', 'INCONSISTENCIA DE CADASTRO', 
                'O', 'OUTRAS INCONSISTENCIAS', 
                'E', 'ERRO', 
                'X', 'EXCLUIDO',
                'V', 'VALIDADO',
                b.status_vobys
            ) AS STATUS_REGISTRO,
            REPLACE(
                JSON_SERIALIZE(
                    JSON_OBJECT(
                        'codigoUnidadeSistemaExterno'   VALUE jt.codigo_unidade,
                        'mes'                           VALUE jt.mes,
                        'idTipoFolha'                   VALUE jt.id_tipo_folha,
                        'codigoExterno'                 VALUE jt.codigo_externo,
                        'codigoRelatorioFolhaPagamento' VALUE jt.codigo_relatorio,
                        'competencia'                   VALUE jt.competencia,
                        'pagamentos'                    VALUE (
                            SELECT JSON_ARRAYAGG(
                                       JSON_OBJECT(
                                           'codigoSefaz'          VALUE b.codigo_sefaz,
                                           'regimePrevidenciario' VALUE p.regime_previdenciario,
                                           'codigoRubrica'        VALUE p.codigo_rubrica,
                                           'tipoVinculo'          VALUE p.tipo_vinculo,
                                           'valor'                VALUE p.valor,
                                           'valorDesconto'        VALUE p.valor_desconto
                                       )
                                       RETURNING CLOB
                                   )
                            FROM JSON_TABLE(b.json_valido, '$.pagamentos[*]'
                                COLUMNS (
                                    regime_previdenciario VARCHAR2(50)  PATH '$.regimePrevidenciario',
                                    codigo_rubrica        VARCHAR2(50)  PATH '$.codigoRubrica',
                                    tipo_vinculo          VARCHAR2(50)  PATH '$.tipoVinculo',
                                    valor                 NUMBER        PATH '$.valor',
                                    valor_desconto        NUMBER        PATH '$.valorDesconto'
                                )
                            ) p
                        )
                        RETURNING CLOB
                    )
                    PRETTY
                ),
                '"pagamentos" :' || CHR(10) || '  [',
                '"pagamentos": ['
            ) AS JSON_CONTEUDO
        FROM base_limpa b,
             JSON_TABLE(b.json_valido, '$'
                 COLUMNS (
                     codigo_unidade   VARCHAR2(100) PATH '$.codigoUnidadeSistemaExterno',
                     mes              NUMBER        PATH '$.mes',
                     id_tipo_folha    NUMBER        PATH '$.idTipoFolha',
                     codigo_externo   VARCHAR2(100) PATH '$.codigoExterno',
                     codigo_relatorio VARCHAR2(100) PATH '$.codigoRelatorioFolhaPagamento',
                     competencia      VARCHAR2(20)  PATH '$.competencia'
                 )
             ) jt
    """
def get_query_auditoria_maternidade_seduc(ano: int, mes: int, folhas_ids=None) -> str:
    """Retorna a consulta Oracle de concomitância de licença maternidade na SEDUC (dedup por CPF + vigência)."""
    filtro_folhas = ""
    if folhas_ids:
        ids_limpos = ", ".join(str(int(x)) for x in folhas_ids)
        filtro_folhas = f"\n              AND f.id_folha IN ({ids_limpos})"

    return f"""
        WITH
        cpf_pessoa_norm AS (
            SELECT
                id_pessoa,
                MAX(
                    NULLIF(REGEXP_REPLACE(NVL(cpf_pessoa, ''), '[^0-9]', ''), '')
                ) AS cpf_digitos
            FROM SW_PUBLICO.pessoa_doc_cpf
            GROUP BY id_pessoa
        ),
        base_seduc AS (
            SELECT
                f.id_folha,
                NVL(f.chave_folha, TO_CHAR(f.id_folha)) AS desc_folha,
                f.ano,
                f.mes,
                p.id_pessoa,
                cpn.cpf_digitos AS cpf,
                CASE
                    WHEN LENGTH(cpn.cpf_digitos) = 11 THEN cpn.cpf_digitos
                    ELSE 'ID_' || TO_CHAR(p.id_pessoa)
                END AS cpf_chave,
                fu.id_funcionario,
                pv.id_pessoa_vinculo,
                COALESCE(
                    NULLIF(TRIM(TO_CHAR(ff.matr_servidor)), ''),
                    NULLIF(TRIM(TO_CHAR(ff.cod_institucional)), ''),
                    NULLIF(TRIM(TO_CHAR(pv.cod_institucional)), '')
                ) AS matricula,
                fr.id_rubrica,
                r.cod_rubrica,
                r.nome_rubrica,
                r.tipo,
                fr.valor_calculado
            FROM SW_SEDUC.folha f
            INNER JOIN SW_SEDUC.folha_func_rubrica fr
                ON fr.id_folha = f.id_folha
            INNER JOIN SW_SEDUC.funcionario fu
                ON fu.id_funcionario = fr.id_funcionario
            INNER JOIN SW_SEDUC.pessoa_vinculo pv
                ON pv.id_pessoa_vinculo = fu.id_pessoa_vinculo
            LEFT JOIN SW_SEDUC.folha_func ff
                ON ff.id_folha = fr.id_folha
               AND ff.id_funcionario = fr.id_funcionario
            INNER JOIN SW_PUBLICO.pessoa p
                ON p.id_pessoa = pv.id_pessoa
            LEFT JOIN cpf_pessoa_norm cpn
                ON cpn.id_pessoa = p.id_pessoa
            INNER JOIN SW_PUBLICO.folha_rubrica r
                ON r.id_rubrica = fr.id_rubrica
            WHERE f.ano = :ano
              AND f.mes = :mes
              AND NVL(fr.valor_calculado, 0) <> 0{filtro_folhas}
        ),
        licencas AS (
            SELECT
                ano,
                mes,
                cpf_chave,
                MAX(cpf)             AS cpf,
                id_folha             AS folha_lic,
                id_rubrica           AS id_rub_lic,
                cod_rubrica          AS cod_lic,
                nome_rubrica         AS desc_lic,
                LISTAGG(DISTINCT TO_CHAR(id_pessoa), ', ')
                    WITHIN GROUP (ORDER BY id_pessoa) AS ids_pessoa_lic,
                LISTAGG(DISTINCT matricula, ', ')
                    WITHIN GROUP (ORDER BY matricula) AS matriculas_lic,
                SUM(valor_calculado) AS vl_lic
            FROM base_seduc
            WHERE tipo = 'R'
              AND id_rubrica IN (1553010, 1554787, 1555026, 2116209)
            GROUP BY
                ano,
                mes,
                cpf_chave,
                id_folha,
                id_rubrica,
                cod_rubrica,
                nome_rubrica
        ),
        pagamentos_por_cpf AS (
            SELECT
                cpf_chave,
                SUM(valor_calculado) AS vl_pag_seduc,
                COUNT(DISTINCT id_pessoa) AS qtd_id_pessoa,
                LISTAGG(DISTINCT TO_CHAR(id_pessoa), ', ')
                    WITHIN GROUP (ORDER BY id_pessoa) AS ids_pessoa_pag,
                LISTAGG(
                    DISTINCT id_folha || ':' || NVL(cod_rubrica, TO_CHAR(id_rubrica)),
                    ', '
                    ON OVERFLOW TRUNCATE '...' WITH COUNT
                ) WITHIN GROUP (ORDER BY id_folha, id_rubrica) AS folhas_pag
            FROM base_seduc
            WHERE tipo = 'R'
              AND id_rubrica NOT IN (1553010, 1554787, 1555026, 2116209)
            GROUP BY cpf_chave
        ),
        matriculas_por_cpf AS (
            SELECT
                cpf_chave,
                LISTAGG(DISTINCT matricula, ', ')
                    WITHIN GROUP (ORDER BY matricula) AS matriculas_func
            FROM base_seduc
            WHERE matricula IS NOT NULL
            GROUP BY cpf_chave
        ),
        licencas_vigencia AS (
            SELECT
                b.cpf_chave,
                MAX(ffl.data_cadastro)         AS dt_cadastro_lic,
                MIN(ffl.data_inicio_aquisicao) AS dt_inicio_lic,
                MAX(ffl.data_fim_aquisicao)    AS dt_fim_lic,
                MAX(ffl.data_prevista_retorno) AS dt_prev_retorno,
                MAX(ffl.data_interrupcao)      AS dt_interrupcao,
                MAX(ffl.dias_licenca)          AS dias_licenca,
                LISTAGG(
                    DISTINCT COALESCE(
                        REGEXP_SUBSTR(ffl.observacao, '000[0-9]{2}\\.[0-9]{6}/[0-9]{4}-[0-9]{2}'),
                        TO_CHAR(ffl.id_func_frequencia_licenca)
                    ),
                    ', '
                    ON OVERFLOW TRUNCATE '...' WITH COUNT
                ) WITHIN GROUP (ORDER BY ffl.id_func_frequencia_licenca) AS processos_sei
            FROM (
                SELECT DISTINCT cpf_chave, id_funcionario
                FROM base_seduc
            ) b
            INNER JOIN SW_SEDUC.func_freq_licenca ffl
                ON ffl.id_funcionario = b.id_funcionario
            WHERE ffl.id_licenca = 14
            GROUP BY b.cpf_chave
        )
        SELECT
            l.ano,
            l.mes,
            l.cpf,
            l.cpf_chave,
            pp.qtd_id_pessoa,
            pp.ids_pessoa_pag      AS id_pessoa,
            l.ids_pessoa_lic,
            mc.matriculas_func,
            l.matriculas_lic,
            TO_CHAR(lv.dt_cadastro_lic, 'DD/MM/YYYY HH24:MI:SS') AS dt_cadastro_lic,
            TO_CHAR(lv.dt_inicio_lic, 'DD/MM/YYYY')   AS dt_inicio_lic,
            TO_CHAR(lv.dt_fim_lic, 'DD/MM/YYYY')      AS dt_fim_lic,
            TO_CHAR(lv.dt_prev_retorno, 'DD/MM/YYYY') AS dt_prev_retorno,
            TO_CHAR(lv.dt_interrupcao, 'DD/MM/YYYY')  AS dt_interrupcao,
            lv.dias_licenca,
            lv.processos_sei,
            l.folha_lic,
            l.cod_lic,
            l.desc_lic,
            l.vl_lic,
            pp.vl_pag_seduc,
            CASE
                WHEN ROW_NUMBER() OVER (PARTITION BY l.cpf_chave ORDER BY l.folha_lic, l.cod_lic) = 1
                THEN pp.vl_pag_seduc
                ELSE 0
            END AS vl_pag_seduc_unico,
            COUNT(*) OVER (PARTITION BY l.cpf_chave) AS qtd_linhas_pessoa,
            pp.folhas_pag,
            CASE
                WHEN EXISTS (
                    SELECT 1
                    FROM base_seduc b_mesma
                    WHERE b_mesma.cpf_chave = l.cpf_chave
                      AND b_mesma.id_folha  = l.folha_lic
                      AND b_mesma.tipo      = 'R'
                      AND b_mesma.id_rubrica NOT IN (1553010, 1554787, 1555026, 2116209)
                ) THEN 'MESMA_FOLHA_E_OUTRA'
                ELSE 'OUTRA_FOLHA_SEDUC'
            END AS tp_concom
        FROM licencas l
        INNER JOIN pagamentos_por_cpf pp
            ON pp.cpf_chave = l.cpf_chave
        LEFT JOIN matriculas_por_cpf mc
            ON mc.cpf_chave = l.cpf_chave
        LEFT JOIN licencas_vigencia lv
            ON lv.cpf_chave = l.cpf_chave
        ORDER BY tp_concom, l.cpf_chave, l.folha_lic
    """

