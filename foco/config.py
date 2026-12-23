"""Preferências do Gabriel. Ajuste aqui sem mexer no resto do código."""

HOME_CITY = "Blumenau, SC"
HOME_LATLON = (-26.9194, -49.0661)

MAX_KM = 300                      # distância máxima normal
BIG_EVENT_PHOTOGRAPHERS = 8       # PR/RS só entram com pelo menos isso de fotógrafos/lista de espera
HUGE_EVENT_PHOTOGRAPHERS = 20     # acima de MAX_KM só se for desse tamanho
DAYS_AHEAD = 365                  # quantos dias pra frente olhar (listas de espera abrem cedo)

WATCH_RADIUS_KM = 300             # raio (linha reta) do vigia rápido de eventos novos
WATCH_SECONDS = 180               # intervalo do vigia rápido
QUIET_HOURS = (22, 7)             # nesse período o aviso de evento chega sem som

GOOD_SCORE = 6.0                  # a partir dessa nota o evento vira "recomendado"
DEADLINE_ALERT_HOURS = 36         # avisar quando faltar menos que isso pro cadastro fechar

# Palavras no título que você não quer ver (minúsculas). Ex.: ["treinos beira-mar"]
IGNORE_TITLE_WORDS = []

# Peso base por tipo de evento (0–4), calibrado pelo seu faturamento de 2026:
# corridas de rua e festas são onde você vende mais; treinos e torneios pequenos, menos.
SPORT_WEIGHTS = [
    (["oktoberfest", "festa", "social", "show", "festival", "musical"], 4),
    (["corrida de rua", "corrida", "run", "maratona", "night run"], 4),
    (["trail", "trekking", "montanha", "cross"], 3),
    (["atletismo", "triathlon", "multiesporte", "ciclismo", "mtb", "pedal"], 3),
    (["torcida", "futebol", "jogo"], 2),
    (["treino", "treinão"], 1),
]
SPORT_DEFAULT = 2

# Sales / relatórios
REPORT_HOUR = 9                   # relatório diário (horário de Brasília)
EVENT_CHECK_HOURS = tuple(range(7, 23))  # checa eventos novos de hora em hora, 7h–22h
MORNING_SUMMARY_HOUR = 7          # resumo com os melhores eventos abertos
WEEKLY_REPORT_WEEKDAY = 0         # segunda-feira

# Contas da Foco. A primeira é a principal (eventos, relatórios, comandos). As outras só entram
# quando o secret da sessão existe. "env" é o nome do secret, nunca o cookie.
ACCOUNTS = [
    {"id": "empresa", "label": "Aspekto (CNPJ)", "env": "FOCO_COOKIE", "chat_env": "TELEGRAM_CHAT_ID"},
    {"id": "conta2", "label": "Conta 2 (CPF)", "env": "FOCO_COOKIE_2", "chat_env": "TELEGRAM_CHAT_ID_2"},
]
