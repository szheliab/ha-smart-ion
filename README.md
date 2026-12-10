# ha-smart-ion

Українською | [English](README.en.md)

![release](https://img.shields.io/github/v/release/szheliab/ha-smart-ion)
![issues](https://img.shields.io/github/issues/szheliab/ha-smart-ion)
![code size](https://img.shields.io/github/languages/code-size/szheliab/ha-smart-ion)
![last commit](https://img.shields.io/github/last-commit/szheliab/ha-smart-ion)
[![Home Assistant Marketplace](https://img.shields.io/badge/Home_Assistant-Marketplace-41BDF5.svg)](https://contributors.home-assistant.io/marketplace/)
[![Validate with hassfest and Marketplace (HACS action)](https://github.com/szheliab/ha-smart-ion/actions/workflows/validate.yml/badge.svg)](https://github.com/szheliab/ha-smart-ion/actions/workflows/validate.yml)

Підтримка Modbus для Home Assistant для 8-канальних модулів реле/контакторів
[**Smart iON CS-8**](https://smart-ion.com/product/cs-8/), побудована на основі
[нового фреймворку Modbus Connection](https://developers.home-assistant.io/docs/modbus/introduction).

![Модуль Smart iON CS-8](./media/product_cs-8.png)

Кожен модуль Smart iON CS-8 надає:

- 8 керованих релейних котушок (`0x000`-`0x007`),
- 8 дискретних входів (`0x000`-`0x007` через функцію `0x02`),
- діагностику у вхідних регістрах (назва модуля, серійний номер, прошивка, час
  роботи, лічильники запитів/помилок),
- налаштування у регістрах утримання (`0x0100`-`0x0104`, `0x0302`, `0x0401`, `0x0404`).

Цей репозиторій містить дві незалежні складові:

## Структура проєкту

```
ha-smart-ion/
├── custom_components/smart_ion/  # кастомна інтеграція для Marketplace
├── device-library/               # окремий Python-пакет smart-ion-modbus
│   ├── src/smart_ion/            # модель пристрою/компонентів (реле, входи, діагностика, налаштування, таймери)
│   ├── tests/                    # набір тестів pytest
│   └── script/                   # допоміжні скрипти format/check/query
├── config/                       # конфігурація HA у devcontainer для локального тестування custom_components/
├── scripts/                      # скрипти setup/develop/lint 
├── hacs.json                     # маніфест Marketplace/HACS
└── README.md                     # цей файл
```

## [`custom_components/smart_ion/`](custom_components/smart_ion) — кастомна інтеграція для Home Assistant Marketplace

Кастомна інтеграція, яку можна встановити через Home Assistant Marketplace (раніше HACS), на основі шаблону
[`ludeeus/integration_blueprint`](https://github.com/ludeeus/integration_blueprint).

### Про інтеграцію

[Smart iON CS-8](https://smart-ion.com/product/cs-8/) — це 8-канальний модуль
реле/контакторів з 8 дискретними входами, яким керують через Modbus (RS-485).
Інтеграція дозволяє Home Assistant вмикати реле, читати стан входів та
переглядати або змінювати налаштування модуля. Обмін даними **виключно
локальний**, хмарний обліковий запис не потрібен.

### Встановлення через Home Assistant Marketplace

1. Натисніть **Open Marketplace repository** (Home Assistant 2026.11+: **Settings → Marketplace**).
   Marketplace запропонує додати `https://github.com/szheliab/ha-smart-ion` як
   власний репозиторій (категорія: Integration), після чого встановіть
   "Smart iON CS-8" і перезапустіть Home Assistant. Для Home Assistant до 2026.11
   використовуйте [посилання HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=szheliab&repository=ha-smart-ion&category=integration).

   [![Open your Home Assistant instance and open this repository in the Home Assistant Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=szheliab&repository=ha-smart-ion&category=integration)
2. Натисніть **Add integration** або перейдіть у **Settings → Devices &
   Services → Add Integration**, знайдіть "Smart iON CS-8" і запустіть
   майстер налаштування.

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=smart_ion)

### Встановлення вручну

Скопіюйте `custom_components/smart_ion` у теку `config/custom_components`
вашого Home Assistant і перезапустіть Home Assistant.

### Можливості

- Майстер налаштування підтримує підключення через TCP / RTU-over-TCP шлюзи
  (наприклад, конвертер Waveshare RS485-Ethernet) та пряме серійне
  з'єднання (RS-485/USB), а також дозволяє змінити параметри
  з'єднання/таймауту після встановлення через переналаштування інтеграції.
- 8 сутностей `switch` на модуль — по одній на кожне реле.
- 8 сутностей `binary_sensor` на модуль — по одній на кожен дискретний вхід.
- діагностичні/робочі/налаштувальні сутності `sensor` для ідентифікації
  модуля, прошивки, часу роботи, лічильників запитів/помилок та регістрів
  налаштувань (`0x0100`-`0x0104`, `0x0302`, `0x0401`, `0x0404`).
- 2 сутності `number` для запису тривалості дебаунсу та порогу довгого
  натискання.
- 8 сутностей `select` для налаштування типу перемикача кожного входу
  (імпульсний або з фіксацією).
- 8 сутностей `select` для налаштування поведінки кожного реле при вмиканні
  живлення: `off` (вимкнено), `on` (увімкнено) або `previous state`
  (попередній стан) — регістри `0x0401` та `0x0404`. Варіант `on` потребує
  прошивки 1.60+; на старіших модулях доступні лише `off` і `previous state`.
  Згідно з інструкцією CS-8, ці регістри діють лише для виходів із відв'язаним
  входом (`0x0402`) або прив'язаним входом у тригерному режимі (`0x0302`);
  реле, прив'язане до входу з фіксацією, слідує за цим входом.
- Один запис конфігурації на кожен фізичний модуль CS-8, тож декілька модулів за
  одним шлюзом (з різними Modbus-адресами) налаштовуються незалежно один від
  одного..

### Налаштування

Все налаштування виконується через інтерфейс користувача. Оберіть спосіб
підключення:

- **TCP / RTU-over-TCP** — хост, порт (за замовчуванням `502`), framer
  (`rtu` для шлюзів RTU-over-TCP, `socket` для нативного Modbus TCP), адреса
  пристрою (за замовчуванням `7`), таймаут і затримка підключення.
- **Серійний порт** — шлях до пристрою, швидкість передачі, біти даних,
  парність, стоп-біти, адреса пристрою, таймаут і затримка підключення.

### Оновлення даних

Інтеграція локально опитує модуль кожні 5 секунд для отримання стану реле та
входів. Регістри діагностики та налаштувань оновлюються кожне п'яте опитування
(приблизно кожні 25 секунд) і одразу після зміни налаштування. Якщо модуль
перестає відповідати, його сутності стають недоступними та відновлюються
самостійно, щойно він знову відповість (один пропущений опит терпимий, а модуль,
що мовчить, опитується раз на 30 секунд замість 5). Усі модулі за одним шлюзом
або серійним портом використовують **одне** Modbus-з'єднання, тож їхні запити
стають у чергу на шині, а не стикаються. Якщо з'єднання розривається, наступне
опитування відновлює його.

### Видалення інтеграції

1. Перейдіть у **Settings → Devices & Services** і відкрийте **Smart iON CS-8**.
2. Відкрийте меню (⋮) запису модуля та оберіть **Delete**. Повторіть для
   кожного налаштованого модуля.
3. Modbus-з'єднання закривається, а пристрій і сутності модуля видаляються з
   Home Assistant.
4. За бажанням видаліть інтеграцію з Marketplace (**Settings → Marketplace → Smart iON CS-8 →
   Remove**; у старіших версіях **HACS → Smart iON CS-8 → Remove**) або теку `config/custom_components/smart_ion`, якщо вона була
   встановлена вручну, і перезапустіть Home Assistant.

Видалення інтеграції не змінює жодних налаштувань, збережених у модулі.

### Розробка

Тести інтеграції запускаються командою `pip install -r requirements_test.txt && pytest`.
Дивіться [CONTRIBUTING.md](CONTRIBUTING.md) щодо процесу розробки на основі
devcontainer (за зразком
[`ludeeus/integration_blueprint`](https://github.com/ludeeus/integration_blueprint)).

### Діагностика модуля, що не відповідає

Кожна плата має діагностичний сенсор **Communication success rate** (частка останніх 50 опитувань із коректною відповіддю; залишається доступним, поки плата не відповідає, а в атрибуті `last_error` — остання помилка). Значення між 0 % і 100 % означає шум на лінії, 0 % — тишу. Якщо плата відповідає спотворено або мовчить, перевірте:

- адресу, швидкість і формат даних плати (за замовчуванням 9600, 8N2) — вони мають збігатися з іншими платами та шлюзом;
- що A/B RS-485 не переплутані, підключена спільна «земля», а термінатори стоять лише на двох кінцях шини;
- діагностику самої плати **No-response count** / **CRC error count** (якщо вона взагалі відповідає).

## [`device-library/`](device-library)

Окрема Python-бібліотека для моделювання пристрою (`smart-ion-modbus`),
побудована на [`modbus-connection`](https://pypi.org/project/modbus-connection/)
і створена за зразком
[`Tom-Bom-badil/trovis-modbus`](https://github.com/Tom-Bom-badil/trovis-modbus).
Вона не залежить від Home Assistant і може використовуватися окремо
(включно з CLI `smart-ion-query`) або як залежність кастомної інтеграції
вище.

## Підтримувана карта регістрів пристрою

- 8 релейних котушок за адресами `0x000`-`0x007`
- 8 дискретних входів за адресами `0x000`-`0x007`
- діагностика у вхідних регістрах: `0x00BB`, `0x00C0`, `0x00CC`, `0x0205`,
  `0x020A`, `0x020C`, `0x020E`, `0x0210`
- налаштування у регістрах утримання: `0x0100`-`0x0104`, `0x0302`, `0x0421`-`0x0428`,
  `0x0431`-`0x0438`
