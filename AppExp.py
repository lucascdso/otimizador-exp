import streamlit as st
import pandas as pd
import numpy as np
from thefuzz import process

# --- Configurações da Página ---
st.set_page_config(page_title="Otimizador Logístico MKP", layout="wide")
st.title("📦 Otimizador Logístico - Expedição Marketplace")
st.markdown("""
Este aplicativo analisa a base de expedição, calcula o impacto ponderado de alterações nos prazos 
prometidos e recomenda ações (+/- dias) para atingir as metas de NS e Prazo.
""")

# --- Funções Auxiliares ---
def calcular_metricas_globais(df, col_ns, col_prazo):
    """Calcula NS e Prazo ponderados pela Qtd de Pedidos"""
    vol_total = df['Qtd Pedidos'].sum()
    ns_global = np.average(df[col_ns], weights=df['Qtd Pedidos'])
    prazo_global = np.average(df[col_prazo], weights=df['Qtd Pedidos'])
    return ns_global, prazo_global

def buscar_seller_fuzzy(nome_busca, lista_sellers):
    """Encontra o nome do seller mais parecido com o digitado"""
    match, score = process.extractOne(nome_busca, lista_sellers)
    return match if score >= 60 else None

# --- Upload do Arquivo ---
uploaded_file = st.file_uploader("Suba a base analítica (CSV)", type=['csv'])

if uploaded_file:
    # Lendo o CSV
    df = pd.read_csv(uploaded_file)
    
    # Validação rápida de colunas necessárias
    cols_necessarias = ['Seller', 'Qtd Pedidos', 'Prazo Prometido (Dias Úteis)', 'NS (Atual)', 
                        'NS (-3)', 'NS (-2)', 'NS (-1)', 'NS (+1)', 'NS (+2)', 'NS (+3)']
    
    if not all(col in df.columns for col in cols_necessarias):
        st.error(f"Erro: O arquivo deve conter as colunas: {', '.join(cols_necessarias)}")
    else:
        # Métricas Iniciais
        ns_atual, prazo_atual = calcular_metricas_globais(df, 'NS (Atual)', 'Prazo Prometido (Dias Úteis)')
        
        st.divider()
        col1, col2 = st.columns(2)
        with col1:
            st.metric("NS Global Atual (Ponderado)", f"{ns_atual*100:.2f}%")
        with col2:
            st.metric("Prazo Prometido Atual (Ponderado)", f"{prazo_atual:.2f} dias úteis")
            
        st.divider()
        
        # --- Entradas de Simulação ---
        st.subheader("🎯 Definição de Metas")
        col_meta1, col_meta2 = st.columns(2)
        meta_ns = col_meta1.number_input("Meta de NS (%)", min_value=0.0, max_value=100.0, value=float(ns_atual*100)) / 100
        meta_prazo = col_meta2.number_input("Meta de Prazo (Dias Úteis)", min_value=0.0, value=float(prazo_atual))
        
        st.subheader("🛠️ Regras Específicas por Seller")
        st.markdown("Digite o nome do seller (mesmo que parcial) e o prazo fixo desejado para ele. Isso travará este seller na otimização.")
        
        # Input dinâmico de sellers
        seller_input = st.text_area("Formato: Nome do Seller, Prazo Fixo (um por linha). Ex: \nCarrefour, 2.0\nFast Shop, 1.5")
        regras_especificas = {}
        if seller_input:
            linhas = seller_input.strip().split('\n')
            for linha in linhas:
                if ',' in linha:
                    nome, prazo = linha.split(',')
                    nome_match = buscar_seller_fuzzy(nome.strip(), df['Seller'].tolist())
                    if nome_match:
                        try:
                            regras_especificas[nome_match] = float(prazo.strip())
                        except ValueError:
                            st.warning(f"Valor de prazo inválido para {nome_match}")
            
            if regras_especificas:
                st.success(f"Sellers identificados: {', '.join([f'{k} ({v}d)' for k,v in regras_especificas.items()])}")

        # --- Motor de Otimização (Greedy Heuristic) ---
        if st.button("🚀 Rodar Otimização"):
            df_otimizado = df.copy()
            
            # Colunas de trabalho
            cenarios = ['-3', '-2', '-1', 'Atual', '+1', '+2', '+3']
            df_otimizado['Cenário Recomendado'] = 'Atual'
            df_otimizado['Novo Prazo'] = df_otimizado['Prazo Prometido (Dias Úteis)']
            df_otimizado['Novo NS'] = df_otimizado['NS (Atual)']
            
            # 1. Aplicar regras específicas (travadas)
            for seller, prazo_fixo in regras_especificas.items():
                idx = df_otimizado[df_otimizado['Seller'] == seller].index
                if not idx.empty:
                    df_otimizado.loc[idx, 'Novo Prazo'] = prazo_fixo
                    # Interpolação/aproximação simples do NS baseado no delta do prazo
                    delta_prazo = prazo_fixo - df_otimizado.loc[idx, 'Prazo Prometido (Dias Úteis)'].values[0]
                    closest_scenario = max(-3, min(3, int(round(delta_prazo))))
                    cenario_str = 'Atual' if closest_scenario == 0 else (f"+{closest_scenario}" if closest_scenario > 0 else str(closest_scenario))
                    
                    col_cenario = f"NS ({cenario_str})" if cenario_str != 'Atual' else 'NS (Atual)'
                    df_otimizado.loc[idx, 'Novo NS'] = df_otimizado.loc[idx, col_cenario]
                    df_otimizado.loc[idx, 'Cenário Recomendado'] = f"Fixo ({prazo_fixo}d)"
            
            # 2. Heurística Simples para os demais sellers
            # Objetivo: Se NS está abaixo da meta, aumentar prazo onde o ganho de NS por dia é maior.
            # Se Prazo está acima da meta, diminuir prazo onde a perda de NS por dia é menor.
            
            sellers_livres = df_otimizado[~df_otimizado['Seller'].isin(regras_especificas.keys())].index
            
            # Calcula sensibilidade (Marginal Gain/Loss)
            df_otimizado['Ganho_NS_Mais1'] = df_otimizado['NS (+1)'] - df_otimizado['NS (Atual)']
            df_otimizado['Perda_NS_Menos1'] = df_otimizado['NS (Atual)'] - df_otimizado['NS (-1)']
            
            vol_total = df_otimizado['Qtd Pedidos'].sum()
            
            # Simulação Passo a Passo (Iterativa)
            loop_limit = 500 # Prevenir loop infinito
            iterations = 0
            
            while iterations < loop_limit:
                ns_sim, prazo_sim = calcular_metricas_globais(df_otimizado, 'Novo NS', 'Novo Prazo')
                
                # Critério de parada: bateu as duas metas ou não pode mais mover
                if ns_sim >= meta_ns and prazo_sim <= meta_prazo:
                    break
                    
                if ns_sim < meta_ns:
                    # Precisa aumentar NS (Logo, aumentar prazo)
                    # Escolher seller livre que dá o maior ganho de NS com menor impacto no prazo total
                    candidatos = df_otimizado.loc[sellers_livres]
                    candidatos = candidatos[candidatos['Cenário Recomendado'].isin(['-3', '-2', '-1', 'Atual', '+1', '+2'])]
                    if candidatos.empty: break
                    
                    # Score = Ganho de NS ponderado / Aumento de 1 dia ponderado
                    candidatos['Score'] = candidatos['Ganho_NS_Mais1'] * candidatos['Qtd Pedidos']
                    melhor_idx = candidatos['Score'].idxmax()
                    
                    # Atualiza o cenário deste seller +1
                    cenario_atual = df_otimizado.loc[melhor_idx, 'Cenário Recomendado']
                    novo_val = 1 if cenario_atual == 'Atual' else int(cenario_atual) + 1
                    novo_str = 'Atual' if novo_val == 0 else (f"+{novo_val}" if novo_val > 0 else str(novo_val))
                    
                    df_otimizado.loc[melhor_idx, 'Cenário Recomendado'] = novo_str
                    df_otimizado.loc[melhor_idx, 'Novo Prazo'] += 1
                    df_otimizado.loc[melhor_idx, 'Novo NS'] = df_otimizado.loc[melhor_idx, f"NS ({novo_str})" if novo_str != 'Atual' else 'NS (Atual)']
                    
                elif prazo_sim > meta_prazo:
                    # Precisa reduzir Prazo (Logo, reduzir NS)
                    # Escolher seller livre cuja perda de NS seja a menor possível ao reduzir 1 dia
                    candidatos = df_otimizado.loc[sellers_livres]
                    candidatos = candidatos[candidatos['Cenário Recomendado'].isin(['-2', '-1', 'Atual', '+1', '+2', '+3'])]
                    if candidatos.empty: break
                    
                    candidatos['Score_Perda'] = candidatos['Perda_NS_Menos1'] * candidatos['Qtd Pedidos']
                    melhor_idx = candidatos['Score_Perda'].idxmin()
                    
                    cenario_atual = df_otimizado.loc[melhor_idx, 'Cenário Recomendado']
                    novo_val = -1 if cenario_atual == 'Atual' else (int(cenario_atual.replace('+','')) - 1)
                    novo_str = 'Atual' if novo_val == 0 else (f"+{novo_val}" if novo_val > 0 else str(novo_val))
                    
                    df_otimizado.loc[melhor_idx, 'Cenário Recomendado'] = novo_str
                    df_otimizado.loc[melhor_idx, 'Novo Prazo'] -= 1
                    df_otimizado.loc[melhor_idx, 'Novo NS'] = df_otimizado.loc[melhor_idx, f"NS ({novo_str})" if novo_str != 'Atual' else 'NS (Atual)']
                
                iterations += 1

            # --- Resultados ---
            st.subheader("📊 Resultados da Otimização")
            ns_final, prazo_final = calcular_metricas_globais(df_otimizado, 'Novo NS', 'Novo Prazo')
            
            res_col1, res_col2 = st.columns(2)
            res_col1.metric("Novo NS Global Estimado", f"{ns_final*100:.2f}%", f"{(ns_final - ns_atual)*100:.2f} p.p.")
            res_col2.metric("Novo Prazo Global Estimado", f"{prazo_final:.2f} dias", f"{prazo_final - prazo_atual:.2f} dias", delta_color="inverse")
            
            # Calculando Impactos Isolados no TODO
            df_otimizado['Impacto NS Todo (p.p)'] = ((df_otimizado['Novo NS'] - df_otimizado['NS (Atual)']) * (df_otimizado['Qtd Pedidos'] / vol_total)) * 100
            df_otimizado['Impacto Prazo Todo (Dias Abs)'] = (df_otimizado['Novo Prazo'] - df_otimizado['Prazo Prometido (Dias Úteis)']) * (df_otimizado['Qtd Pedidos'] / vol_total)
            
            tabela_final = df_otimizado[['Seller', 'Qtd Pedidos', 'Prazo Prometido (Dias Úteis)', 'NS (Atual)', 
                                         'Cenário Recomendado', 'Novo Prazo', 'Novo NS', 
                                         'Impacto NS Todo (p.p)', 'Impacto Prazo Todo (Dias Abs)']].copy()
            
            # Formatação visual
            tabela_final['NS (Atual)'] = (tabela_final['NS (Atual)'] * 100).round(2).astype(str) + '%'
            tabela_final['Novo NS'] = (tabela_final['Novo NS'] * 100).round(2).astype(str) + '%'
            tabela_final['Impacto NS Todo (p.p)'] = tabela_final['Impacto NS Todo (p.p)'].round(3)
            tabela_final['Impacto Prazo Todo (Dias Abs)'] = tabela_final['Impacto Prazo Todo (Dias Abs)'].round(3)
            
            st.dataframe(tabela_final, use_container_width=True)
            
            # Exportar CSV
            csv_export = tabela_final.to_csv(index=False).encode('utf-8')
            st.download_button(
                label="📥 Baixar Tabela de Ações Recomendadas (CSV)",
                data=csv_export,
                file_name='recomendacoes_logistica_otimizada.csv',
                mime='text/csv',
            )