# Game Brief: Echo Tático

## In your words
"Um jogo baseado no jogo Bullet Echo (criar em /storage/emulated/0/Documents/Bullet/Inicial)". Escolha da fatia inicial: "Loop cone+contato (Recomendado)".

**Pitch:** Um shooter top-down tático onde você só enxerga o que está no seu cone de luz e precisa eliminar bots antes que eles te encontrem.

**Genre:** top-down tactical shooter / stealth-lite

**Controls:** WASD para mover + mouse para mirar e atirar. *(guessed)*

**Question:** O loop "visão limitada + eliminar bots" fica tenso e legível em 60–90 segundos?

**Hooks:** visão limitada por cone (você não vê o mapa todo); leitura tática por posicionamento; partidas curtas.

**Intent:** *(provisional)* sem meta de progressão; falha suave (reinício rápido); payoff cresce com a leitura da arena.

## Look and references
- Look: top-down minimalista; arena escura com o cone de luz revelando paredes e inimigos; formas simples e legíveis, paleta escura com destaque claro no cone. *(guessed)*
- References: Bullet Echo (ZeptoLab) — visão limitada e tensão tática.
- View: 2D · Camera: top-down fixo, sem rotação. *(guessed)*

## First minute
O jogador aparece no centro de uma arena pequena, com o cone de luz na direção do mouse. Ele anda com WASD e vê paredes aparecerem conforme o cone as toca. Ainda nada de inimigos por alguns segundos; então um bot entra no canto do cone e dispara. O jogador mira e atira. O primeiro momento em que o gancho paga é quando ele perde um bot de vista atrás de uma parede e precisa se reposicionar para vê-lo de novo. *(guessed)*

## Challenge
O primeiro aperto real chega por volta de 30–60s, quando o segundo bot se aproxima por um lado fora do cone e atira pelas costas. Perder custa só a partida atual (reinício em um clique). Depois, mais bots aparecem na arena. *(guessed)*

## Core loop
- Entrar na arena e mover-se mantendo o cone de luz na direção do perigo.
- Localizar bots no cone, mirar e atirar.
- Esquivar do fogo inimigo que vem de fora da visão.
- Eliminar todos os bots (ou morrer) e reiniciar.

## Goal & fail state
- Goal: eliminar todos os bots da arena (win quando restar zero).
- Fail: a vida do jogador chega a zero (game over, reinicia a partida). *(guessed)*

## Features
- [ ] Movimento do jogador (WASD)
- [ ] Cone de visão com área escura e oclusão por paredes
- [ ] 2 bots inimigos básicos (perseguir/atirar)
- [ ] Mira e tiro do jogador
- [ ] Vida e dano
- [ ] Vitória/derrota com reinício
- [ ] Uma arena pequena com obstáculos

## Avoid
- Sem meta de progressão, sem multiplayer online. *(guessed)*

## Out of scope
- Multiplayer, heróis/gacha, skins, clãs, ranked, 5x5 battle royale, matchmaking, múltiplos modos, áudio avançado, progressão/meta.
- Ping visual de ruído (adiado após o cone ficar legível).

## Build order
1. Cone de visão com área escura e oclusão por paredes (o gancho)
2. Movimento do jogador (WASD)
3. 2 bots inimigos básicos (perseguir/atirar)
4. Mira e tiro do jogador
5. Vida e dano
6. Vitória/derrota com reinício
7. Uma arena pequena com obstáculos

---
**Kill condition:** se o cone de visão não criar tensão legível depois de duas rodadas de ajuste. *(guessed)*

**Who it's for / what they feel:** quem curte tensão tática rápida; sensação de suspense e risco. *(guessed)*

**Games you love / don't:** Bullet Echo (a visão limitada e a tensão tática).
