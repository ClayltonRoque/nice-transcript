silero vad nao esta funcionando corretamente, a ideia é ele identificar os lugares vazios de fala no audio, se ele considera somente silencio total eu acho que nao serve nesse caso, provalvelmente desabilitar ele seja melhor

demucs funciona mais aonde foi encontrado so instrumental nao é cortada ainda, precisa ser cortado.

o qwen 3 esta alucionando demais o forced align nao esta funcionando corretamente, verificar se o qwen 3 instaldo é o de 1.7b e checkar o fluxo do alinhamento forçado com qwen 3 0.6 forced align

criar uma ferramente de corte para os chunks, so marcar o inicio e o fim nao é suficiente. mais antes disso tentar achar uma soluçao com o demucs ou silero para cortar aonde nao tem fala ou criar alguma solução pra isso.

a transcrição deve acontecer em outra pagina, ou sumir com o main menu de seleção do arquivo e as options do worker.

todos os arquivos processados devem ser mostrados ao usuario para ele poder checkar como esta o processo.

usar o mapa de calor e fazer um novo reprossamento dos cantos criticos, se possivel criar chunks especificos para isolar e tentar o reprossamento.

## Plano: mapa de confiabilidade do ASR e reprocessamento seletivo

### Diagnóstico do fluxo atual

- O Whisper retorna, por segmento, `avg_logprob` e `no_speech_probability`. Esses valores hoje são preservados em `raw_segments` e usados somente para decidir qual duplicata manter nos overlaps em `pipeline/merge_segments.py`.
- O Whisper também retorna `language_probability`, mas essa é uma confiança do idioma do áudio inteiro/chunk, não da fidelidade de cada palavra.
- O Qwen3-ASR retorna texto e timestamps, porém o adaptador atual não expõe uma probabilidade de confiança equivalente. Os timestamps são marcados como `aligned`, mas isso não significa que o texto esteja semanticamente correto.
- O Forced Aligner do Qwen é usado atualmente apenas para alinhar uma letra conhecida, quando a seleção cobre o áudio inteiro. Ele não corrige sozinho uma transcrição ruim.
- Portanto, o mapa de calor ainda precisa ser criado; não deve ser baseado em uma única métrica nem apresentar o valor como uma verdade absoluta.

### Objetivo do recurso

Permitir que o usuário veja quais partes da transcrição merecem atenção, escolha se deseja reprocessá-las e selecione o modelo/estratégia para a segunda tentativa, sem executar novamente o áudio inteiro.

### Fase 1 — modelo de qualidade e dados persistidos

1. Criar uma função central de avaliação, por exemplo `pipeline/asr_quality.py`, que receba um segmento e retorne:
   - `quality_score` normalizado entre 0 e 1;
   - `quality_level`: `good`, `attention` ou `critical`;
   - `quality_reasons`, como `low_logprob`, `possible_no_speech`, `overlap_disagreement` ou `qwen_confidence_unavailable`.
2. Para Whisper, combinar `avg_logprob` com `no_speech_probability`, usando limiares configuráveis. O score deve ser calibrado com áudios reais antes de definir os valores padrão.
3. Para Qwen, não inventar uma probabilidade. Usar um estado de confiança indireta, baseado em sinais como texto vazio, repetição, caracteres suspeitos, divergência entre execuções/modelos e inconsistências de timestamp. O resultado deve informar que é uma heurística.
4. Persistir esses campos nos segmentos finais e manter também o modelo, backend e tentativa que produziram cada segmento.
5. Criar testes unitários para a classificação e testes de regressão para não alterar a deduplicação dos overlaps.

### Fase 2 — mapa de calor na interface

1. Exibir uma barra/timeline da transcrição com cores por nível de qualidade:
   - verde: qualidade aceitável;
   - amarelo: revisar;
   - vermelho: candidato a reprocessamento;
   - cinza: confiança indisponível.
2. Aplicar a cor ao segmento e não apenas ao chunk inteiro, pois um chunk de 45 segundos pode conter somente uma frase problemática.
3. Ao clicar em uma região, mostrar texto, tempo, score, motivos e modelo utilizado.
4. Adicionar controles para selecionar:
   - todos os segmentos críticos;
   - críticos + atenção;
   - segmentos manualmente escolhidos.
5. Exibir claramente que o mapa é um indicador de revisão, não uma garantia de erro ou acerto.

### Fase 3 — reprocessamento seletivo

1. Criar uma ação explícita, por exemplo `Reprocessar regiões de baixa confiança`, disponível somente quando houver candidatos.
2. Antes de enviar, permitir escolher o backend/modelo da nova tentativa:
   - mesmo modelo atual;
   - Whisper alternativo (`tiny`, `small`, `medium`, `turbo`, `large`);
   - Qwen3 `0.6b` ou `1.7b`, quando instalado.
3. Transformar os segmentos selecionados em janelas de áudio novas, agrupando regiões próximas e adicionando contexto de aproximadamente 1–2 segundos em cada lado. Limitar o tamanho máximo da janela para evitar que o ASR perca precisão.
4. Usar o áudio preparado correto (`inference_audio_path` ou stem vocal), preservando o mapa temporal do VAD, o offset original e a origem do áudio.
5. Criar uma tarefa RQ específica de reprocessamento. Ela deve:
   - recortar apenas as janelas escolhidas;
   - executar o modelo selecionado;
   - ajustar os timestamps para a linha do tempo original;
   - calcular a qualidade da nova saída;
   - comparar a saída nova com a antiga.
6. Não substituir silenciosamente a transcrição original. Salvar cada alternativa com `attempt`, `parent_segment_id`, modelo e score.
7. Mostrar o resultado lado a lado e permitir ao usuário aceitar uma região individualmente ou aceitar todas as melhorias. A substituição deve ser transacional para manter uma versão anterior recuperável.

### Fase 4 — API, cache e ciclo de vida

1. Adicionar endpoint para consultar o mapa de qualidade por job.
2. Adicionar endpoint para criar um reprocessamento com a lista de segmentos/janelas e o modelo escolhido.
3. Adicionar endpoint para aceitar ou rejeitar uma alternativa.
4. Usar um job filho ou uma revisão numerada em vez de sobrescrever o job concluído. Isso preserva o resultado original, facilita retry e permite auditoria.
5. Incluir no cache a versão da heurística, modelo, backend, limiar e parâmetros de reprocessamento. Um resultado antigo não pode ser reutilizado depois que a fórmula de qualidade mudar.
6. Impor limites de segurança: quantidade máxima de regiões por operação, duração total reprocessada, número máximo de tentativas e limpeza dos WAVs temporários.

### Ordem recomendada de implementação

1. Extrair a avaliação de qualidade e cobrir com testes.
2. Persistir os metadados de qualidade sem alterar o resultado da transcrição.
3. Implementar o mapa de calor somente para visualização.
4. Implementar reprocessamento de uma região manual, usando o mesmo modelo.
5. Adicionar seleção automática de regiões críticas e escolha de modelo alternativo.
6. Adicionar comparação/aceite de alternativas, cache versionado e limites operacionais.

### Critérios de sucesso

- O usuário consegue localizar visualmente regiões suspeitas e entende por que foram marcadas.
- O reprocessamento envia somente as janelas selecionadas, sem repetir o áudio inteiro.
- A linha do tempo original permanece correta após o recorte e a substituição.
- A transcrição original pode ser restaurada.
- O recurso funciona com Whisper e deixa explícita a ausência de confiança nativa do Qwen, usando heurísticas apenas quando necessário.
