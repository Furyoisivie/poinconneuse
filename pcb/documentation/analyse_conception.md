# Analyse de conception – carte poinçonneuse (shield Raspberry Pi 4B)

**Projet :** PCB_Poinconneuse (KiCad 10.0.7, schéma hiérarchique, PCB 4 couches 100 × 70 mm, 1,6 mm)
**Date :** 16/12/2026
**Mise à jour 16/12/2026 après-midi :** pont VREF des TMC2209 monté (R?03 = 10 k, R?04 = 3,9 k), analyse relancée.
**Mise à jour 16/12/2026 soir :** troisième axe (DRV_OPT) supprimé, remplacé par un port USB-C de programmation du STM32 (série CDC + DFU depuis l'IDE Arduino). Voir [Port USB-C de programmation](#port-usb-c-de-programmation).
**Analyseurs lancés (kicad-happy 3.0.2, run `analysis/2026-12-16_1739`) :** `analyze_schematic.py`, `analyze_pcb.py --full --schematic`, `cross_analysis.py`, `analyze_emc.py`, `analyze_thermal.py`, revue approfondie `analysis/deep_review.json` validée par `deep_review_gate.py` (17 constats vérifiés, 0 mis en quarantaine).
**Fiches utilisées :** le dossier `documentation/` (voir [README.md](README.md)).

## Verdict

**La carte n'est pas encore prête à commander.** Le schéma est sain : l'alimentation suit la conception de référence TI, les protections sont cohérentes et je n'ai trouvé aucune erreur de brochage sur les circuits intégrés vérifiés. En revanche, il reste trois points à corriger avant fabrication :

1. Les 66 vias placés dans des pastilles CMS.
2. C301, trop près du bord de la carte.
3. Le pouvoir de coupure de l'inverseur du ventilateur.

Le courant des TMC2209 est réglé : le pont VREF est monté et plafonne le courant à 0,99 A RMS.

Les deux points de sécurité à traiter ensuite sont le détrompage de J601 et les entrées capteurs en mode 12 V.

## Constats principaux

| Gravité | Problème | Section |
|---|---|---|
| RÉSOLU | TMC2209 : le pont VREF n'était pas monté (VREF en l'air, soit 73 % de la pleine échelle : 1,29 A RMS et environ 2,4 W par driver). Il est maintenant monté avec 10 k / 3,9 k : plafond de 0,99 A RMS et environ 1,4 W. | [Thermique](#thermique) |
| AVERTISSEMENT | Il y a 66 vias dans des pastilles CMS : la soudure risque de couler dans les trous et de mal tenir les passifs. Ce sont des artefacts du routage automatique. | [Fabrication](#fabrication--dfm) |
| AVERTISSEMENT | C301 est à 0,33 mm du bord de carte, et D701, D711, D721 et D731 à environ 0,52 mm. | [Fabrication](#fabrication--dfm) |
| AVERTISSEMENT | SW1 (OS102011MS2QN1) est donné pour « 0.1A @ 12 VDC » alors qu'il porte tout le courant du ventilateur. | [Alimentation](#alimentation) |
| AVERTISSEMENT | J601 (arrêt d'urgence) est le même bornier MSTB que l'entrée 12 V J1. Une inversion de câble envoie 12 V sur U601, dont l'entrée est limitée à 6,5 V. | [Signaux](#signaux) |
| AVERTISSEMENT | Entrées capteurs : en position 12 V de JP601, un capteur à sortie push-pull ou PNP injecte son courant dans +3V3_MCU à travers la BAT54S. | [Signaux](#signaux) |
| AVERTISSEMENT | Les sorties poinçons (AO3400A, SOT-23) ne peuvent pas être validées tant que le courant des électro-aimants n'est pas connu. | [Signaux](#signaux) |
| AVERTISSEMENT | Environ la moitié des références ont un numéro fabricant (35 sur 69, constat SS-002) : résistances, condensateurs et LED génériques. |
| À NOTER | Port USB-C ajouté : USBLC6-2SC6, HRO TYPE-C-31-M-12 et PTS810 n'ont pas de fiche dans `documentation/`, ils sont jugés en cohérence seulement. | [Port USB-C](#port-usb-c-de-programmation) | [Composants](#composants) |
| À NOTER | La règle de perçage du projet est de 0,3 mm, mais les vias thermiques des TMC2209 font 0,2 mm (48 violations DRC). Il faut vérifier que le fabricant accepte 0,2 mm, ce qui est courant en 4 couches. | [Fabrication](#fabrication--dfm) |

## Composants

| Type | Nombre |
|---|---|
| Résistances | 71 |
| Condensateurs | 57 |
| Connecteurs | 19 (dont le USB-C J103) |
| Diodes | 14 |
| Circuits intégrés | 11 |
| LED | 8 |
| Points de test | 7 |
| Transistors | 6 |
| Fusibles | 3 |
| Interrupteurs | 3 (SW1, BOOT0 SW101, RESET SW102) |
| Cavaliers | 2 |
| Inductance, ferrite, quartz | 1 chacun |

Au total : 204 composants, 76 références distinctes et 157 équipotentielles.

Pour 23 références sur 28, la fiche est présente dans `documentation/`. Il manque cinq fiches, détaillées dans la section sur les limites. Les passifs génériques sont jugés **en cohérence seulement** : je vérifie leur valeur par rapport aux fiches des circuits qui les entourent, pas par rapport à leur propre fiche.

## Arbre d'alimentation

```
J1 12 V ─ F1 ─ VIN_FUSED ─ Q1 AOD4185 (anti-inversion) ─ +12V_MOT ─┬─ D1 SMBJ15A + C1 470 µF
                                                                   ├─ 2 × TMC2209 (VS), axes X et Y
                                                                   ├─ SW1 → FAN_V (J2), F601/JP601 → capteurs
                                                                   └─ U1 TPS56637 (EN ≈ 9 V) ─ +5V 5,10 V
                                                                          ├─ U2 LM74700 + Q2 → +5V_PI → Pi 4 (J101 broches 2/4)
                                                                          ├─ D6 BAT54C ─ VIN_LDO ─ U3 AP2112K-3.3 → +3V3_MCU → FB101 → +3V3A
                                                                          └─ SW1 (position 5 V)
Pi 4 → +3V3_PI → EEPROM HAT U102
J103 USB-C VBUS ─ F101 MF-NSMF050 ─ VBUS_USB ─ D6 BAT54C (OU avec +5V) ─ VIN_LDO
```

D6 fait un OU à diodes : le 3,3 V du STM32 vient du 5 V de la carte ou du VBUS de l'USB, le plus haut des deux. Aucun chemin ne renvoie VBUS vers +5V ou +5V_PI. Les deux résistances série de l'UART Pi ↔ STM32 (R106/R107) sont passées à 1 k pour qu'un STM32 alimenté par l'USB n'alimente pas une Pi éteinte par ses broches.

Ce découpage est raw-file verified, d'après la table des broches de l'analyseur de schéma recoupée avec le fichier `.kicad_sch`.

## Revue approfondie (fiche par fiche)

Ces constats sont enregistrés dans `analysis/deep_review.json`. Les extraits cités ont été retrouvés mot pour mot dans les PDF par le contrôleur de la revue, et les calculs viennent des scripts `analysis/helpers/check_*.py`.

### Alimentation

**TPS56637, U1 : conforme à la conception de référence TI** (datasheet-verified, TPS56637 p. 18 fig. 17 et p. 19 table 4).
- L1 vaut 3,3 µH, R8 vaut 20 k et C7 vaut 100 pF : ce sont les valeurs de la référence.
- MODE est relié à 10 k vers la masse, ce qui active l'Eco-mode (p. 12).
- La tension de sortie vaut 0,6 V × (1 + 75 k / 10 k) = **5,10 V** ; la référence utilise 73,2 k pour obtenir 5,0 V. Ce léger excès est plutôt favorable à la Pi.
- La sortie a 3 × 22 µF en 1210 25 V. La fiche demande au moins 20 µF *effectifs* sous la tension de sortie (p. 19). Il y a probablement environ 50 µF effectifs, mais c'est une estimation tant que la fiche Murata GRM32ER71E226KE15L manque.

**Seuil de démarrage** (`check_power.py`).
- Le pont 100 k / 15 k ramène le seuil EN de 1,18 V à environ **9,0 V** sur l'entrée.
- Le 5 V ne démarre donc pas sur une alimentation 12 V qui s'effondre. C'est voulu.

**L1, IHLP-3232DZ-11 3,3 µH.**
- La fiche donne une saturation de 9,7 A et une DCR de 14,0 mΩ (14,9 mΩ max).
- En service, autour de 3,4 A, la crête de courant est d'environ 4,3 A : la marge est large.
- En court-circuit de sortie, à la limite de courant (vallée 8,6 A max, TPS56637 p. 5), la crête atteint 10,4 A : la bobine sature d'environ 7 %, ce qui reste tolérable.

**Plage d'entrée.**
- Le TPS56637 accepte « 4.5-V to 28-V » (p. 1) et le TMC2209 « 4.75-28V » (p. 2).
- La SMBJ15A ne conduit pas à 12 V et écrête au-dessous de ces limites.

**Alimentation de la Pi par le GPIO.**
- La fiche RPi4 (p. 9) demande « 5V at 3A ».
- Le LM74700-Q1 (plage 3,2 à 65 V, démarrage 3,9 V) et Q2 forment une diode idéale vers +5V_PI : une alimentation USB-C branchée sur la Pi ne remonte donc pas dans la carte.
- Le convertisseur de 6 A couvre largement la Pi, le 3,3 V et le ventilateur.

**Protection contre l'inversion de polarité, Q1 AOD4185.**
- La zener D2 (BZT52C12) limite la tension de grille à environ −12 V, dans la limite de ±20 V de la fiche.
- Les pertes valent 0,2 W à 3 A et 0,56 W à 5 A (calibre du fusible). Sans via thermique (constat TV-001), cela donne environ +28 °C au pire. C'est acceptable, et quelques vias sous la languette l'amélioreraient.

**SW1, inverseur du ventilateur.**
- La fiche C&K (p. 3) donne « Contact Rating: 0.1A @ 12 VDC ».
- Un ventilateur 40 mm consomme 80 à 200 mA, plus au démarrage : le contact va s'user ou chauffer.
- Bon point : la référence est « non-shorting ». Basculer l'inverseur ne court-circuite donc pas le 12 V avec le 5 V.
- **À faire :** choisir un inverseur d'au moins 0,3 A ou commuter par cavalier, et vérifier le courant du ventilateur retenu.

### Signaux

**Arrêt d'urgence (J601 → U601 74LVC1G17).**
- Le filtre R602 1 k × C601 100 nF (τ = 100 µs) suivi d'un trigger de Schmitt est un bon choix contre les rebonds et les parasites.
- **Risque :** J601 et J1 sont des MSTB 2,5/2-GF-5,08 identiques. Si le 12 V est branché sur J601, l'entrée de U601 dépasse sa tension max de **6,5 V** (SN74LVC1G17 p. 4).
- **À faire :** détromper les borniers (nombre de pôles différent ou embase détrompée), ou ajouter une diode de limitation vers +3V3 après R602.

**Entrées capteurs (J701 à J741).**
- Le tirage de 4,7 k vers 3,3 V et le filtre 1 k / 100 nF (coupure 1,6 kHz) conviennent pour des fins de course.
- **Risque :** la BAT54S (« 200mA », p. 1) est placée *avant* la résistance série. Avec JP601 en position 12 V, un capteur PNP ou push-pull pousse son courant dans +3V3_MCU, que l'AP2112 ne sait pas absorber.
- Les capteurs NPN à collecteur ouvert ne posent aucun problème.
- **À faire :** réserver le mode 12 V aux capteurs NPN (et l'indiquer en sérigraphie), ou ajouter 4,7 à 10 k en série avant la diode.

**Drivers TMC2209.**
- La ligne UART unique, avec 1 k depuis TX, et les adresses à 0 restent cohérentes avec le mode à un seul fil de la fiche.
- STEP et DIR ont un tirage de 10 k vers la masse, et ENN est piloté par le OU (U302) entre EN_x et l'arrêt d'urgence. Un arrêt d'urgence coupe donc les ponts quel que soit l'état du MCU : c'est un bon choix.

**Quartz Y101 (ABLS, standard 18 pF).** Les deux 27 pF en série, plus 3 à 5 pF de capacités parasites, donnent 16,5 à 18,5 pF de charge (`check_crystal.py`). C'est correct.

**EEPROM HAT (CAT24C32).**
- L'adresse est 0x50, avec des tirages de 3,9 k vers +3V3_PI.
- WP est actif par défaut, et JP101 permet la programmation (fiche p. 1 : « Hardware Write Protection for Entire Memory »).

**Contrôle du MCU depuis la Pi ou les boutons.**
- Q101 (2N7002) tire NRST, avec un condensateur de 100 nF sur NRST.
- GPIO27 pilote BOOT0 à travers 1 k, avec un tirage de 10 k vers la masse.
- La Pi peut ainsi réinitialiser le STM32 et le passer en mode bootloader.
- SW101 (BOOT0) tire PB8-BOOT0 vers +3V3_MCU et SW102 (RESET) tire NRST à la masse, en parallèle de ces commandes Pi. La fiche STM32G431 (p. 19) confirme que BOOT0 est lu sur la broche PB8-BOOT0.

### Port USB-C de programmation

Il remplace le troisième driver. Il sert à programmer le STM32 depuis l'IDE Arduino (cœur STM32duino) et à lire le port série.

- **Connecteur J103** (HRO TYPE-C-31-M-12), à plat sur la face composants, face avant au ras du bord droit (x = 200 mm). La Pi est 22,4 mm plus bas : il reste environ 3 mm entre une fiche USB-C surmoulée et les ports USB-A de la Pi (estimation à partir du modèle 3D et de dimensions de fiche typiques).
- **CC1/CC2 :** R111 et R112 de 5,1 k vers la masse. La carte se présente comme un puits USB-C : n'importe quel chargeur ou PC fournit 5 V.
- **D+/D− :** PA12/PA11 du STM32 à travers l'USBLC6-2SC6 (U103), placé près du connecteur. Le tirage 1,5 k de D+ est intégré au STM32G4 (fiche p. 159 : « Embedded USB_DP pull-up »). Longueurs 40,2 et 41,9 mm, écart de 1,7 mm : sans effet en Full Speed (`check_usb.py`).
- **VBUS :** fusible réarmable F101 (MF-NSMF050, 0,5 A), C114 100 nF, puis D6.
- **Charge de D6 (BAT54C)** (`check_usb.py`) : 60 mA réalistes à 135 mA estimés par l'analyseur, soit 30 à 67 % des 200 mA admissibles (fiche p. 2). Dissipation de 48 à 108 mW, jonction de 64 à 94 °C à 40 °C ambiant. Au-delà de 150 mA sur +3V3_MCU, il faudrait une double Schottky plus forte au même brochage.
- **Entrée du régulateur :** environ 4,2 V côté Pi et 3,8 V côté USB. Les deux restent au-dessus des 3,55 V nécessaires à l'AP2112-3.3 (déchet 250 mV, fiche p. 1).

**Réglages Arduino (STM32duino) :**
- carte « Generic STM32G4 series », référence STM32G431CBTx ;
- « USB support » : CDC (generic 'Serial' supersede U(S)ART) ;
- « Upload method » : STM32CubeProgrammer (DFU), qui doit être installé ;
- pour téléverser : maintenir BOOT0, appuyer sur RESET (ou brancher le câble), relâcher BOOT0, puis lancer le téléversement ; appuyer sur RESET ensuite pour démarrer le programme.

**Sorties poinçons et LED (AO3400A).**
- La résistance passante est garantie dès VGS = 2,5 V (fiche p. 1), donc une commande en 3,3 V suffit.
- Les SS34 assurent la roue libre des bobines.
- **Inconnu :** le courant des électro-aimants. Au-delà d'environ 1,5 A, il faudra élargir P1_DRAIN et P2_DRAIN et passer à un MOSFET en boîtier plus gros.

### Thermique

Calculs faits pour 40 °C ambiant (`check_tmc2209_current.py`, `check_power.py`).

| Composant | Dissipation | Tj estimée | Source |
|---|---|---|---|
| **TMC2209 ×2 (X, Y) à 0,99 A RMS (plafond actuel)** | **≈ 1,4 W chacun** | **≈ 82 °C** | Fiche p. 53 (formule) et p. 80 (1,4 W à 1,0 A, 30 K/W) |
| TMC2209 avant correction (VREF en l'air, 1,29 A) | ≈ 2,4 W | ≈ 111 °C | Fiche p. 53 (« Open: 73% ») |
| Shunts 0,11 Ω 2512 (2 par driver) | 0,11 W à 0,99 A (22 % de 0,5 W) | – | Calcul |
| TPS56637, U1 (≈ 3,4 A) | ≈ 0,36 W | ≈ 58 °C | θJA 49,1 °C/W (p. 4) |
| L1 (DCR) | ≈ 0,17 W | – | IHLP 14,9 mΩ max |
| AP2112, U3 (entrée 4,2 V après D6) | 0,05 à 0,12 W | 50 à 63 °C | 184 °C/W en SOT-23-5 (p. 3), `check_usb.py` |
| D6 BAT54C | 48 à 108 mW | 64 à 94 °C | 500 °C/W (p. 2), `check_usb.py` |
| Q1 AOD4185 | 0,2 à 0,56 W | +10 à +28 °C | RDS(on) < 15 mΩ |

**TMC2209 : réglé.**
- Dans la version d'origine, le pont VREF (R?03/R?04) était marqué non monté. VREF restait donc en l'air, ce qui règle le driver à 73 % de la pleine échelle (fiche p. 53), soit 1,29 A RMS à IRUN = 31, la valeur par défaut. Cela donnait environ 2,4 W et 111 °C par driver.
- La première version de ce rapport supposait à tort un pont monté à 2,5 V (1,77 A) : c'était une erreur de lecture, corrigée ici.
- **Correction appliquée :** le pont est monté avec R303/R403 = 10 k et R304/R404 = 3,9 k. VREF vaut 5VOUT × 3,9 / 13,9 = 1,40 V, ce qui plafonne le courant à **0,99 A RMS**, soit environ 1,4 W et 82 °C.
- Le courant reste plafonné même si le firmware ne règle rien. Le futur firmware STM32 peut le baisser encore par IRUN/IHOLD, tant que GCONF.I_scale_analog reste à 1 (valeur par défaut).
- Garde le ventilateur au-dessus des drivers.

L'analyseur thermique automatique ne modélise plus que U1 (26 °C, sans charge connue) : **il ignore les TMC2209 et D6**. Le tableau ci-dessus le complète.

## CEM (pré-conformité)

Score de l'analyseur : 68,5/100, avec 2 erreurs, 52 avertissements et 25 informations. Ce sont des règles heuristiques de pré-conformité, pas un résultat d'essai.

**Plan de couches :**
- F.Cu : signaux et masse.
- In1.Cu : **masse pleine** (remplie à 85 %).
- In2.Cu : alimentations découpées en +5V, +3V3_MCU, +12V_MOT et +5V_PI.
- B.Cu : signaux, masse et +5V_PI.

Les pistes en F.Cu ont donc un retour continu. Les pistes en B.Cu se réfèrent au plan In2 découpé.

| Règle | Tri | Commentaire |
|---|---|---|
| GP-001 FAN_V (erreur) | **Rétrogradé en info** | C'est une alimentation continue commutée, sans découpage : l'écart de plan de référence n'a pas d'effet. |
| GP-001 ×30 (avertissements) | **À garder, en suggestion** | Il s'agit de pistes en B.Cu (OA1/OB1, STEP, DIAG…) qui traversent les coupures de In2. Les sorties moteur commutent vite : si possible, router les signaux rapides en F.Cu, ou poser quelques condensateurs de couplage de 100 nF entre les zones de In2 près des traversées. |
| RP-001 ×19 | **Suggestion** | Il manque des vias de masse aux changements de couche (UART, PUNCH_OUT, DIAG). Ajouter quelques vias de couture GND près des grappes de vias. |
| SW-001 U1 (harmoniques 30-88 MHz) | Normal pour un convertisseur à découpage | Ce qui compte est la boucle d'entrée C2/C3/C4 – U1, qui est compacte. Le mode Eco réduit le découpage à faible charge. |
| IO-001 J601 (erreur) | **Rétrogradé** | Le signal est lent et filtré par R602/C601 : il n'y a pas de risque d'émission. Le vrai sujet est l'immunité aux décharges électrostatiques (voir l'avertissement J601). |
| IO-001 J401 et autres connecteurs moteur ×15 | Info | Les câbles moteur sont la principale antenne. Une ferrite clipsable sur le câble suffit si un essai l'exige. |
| CK-003 SWCLK près de J102 | **Faux positif** | Ce signal n'est actif qu'en débogage. |
| GP-004 remplissage F.Cu 53 % | Faux positif partiel | Le plan de masse In1 est plein. |

## Fabrication / DFM

- **73 vias dans des pastilles** (VP-001) : 25 résistances, 18 condensateurs, 14 pastilles de CI (U1 broche 10, U102, U3, U302…), 9 diodes. Ce sont des artefacts de Freerouting. Il y a deux solutions :
  - décaler les vias hors des pastilles (recommandé pour les passifs) ;
  - commander des vias bouchés et recouverts (IPC-4761 type VII), ce qui coûte plus cher.
- **C301 à 0,33 mm du bord** : c'est l'erreur PM-002. Il faut le décaler d'au moins 0,5 mm vers l'intérieur. D701 à D731 sont aussi à 0,52 mm, ce qui est limite si la carte est détourée en panneau.
- **Vias thermiques :** Q1 n'en a aucun et Q2 en a 5 pour 9 recommandés (TV-001). Ce n'est pas bloquant, vu les dissipations calculées.
- **Perçage de 0,2 mm** sous les TMC2209 : ce trou est sous la règle du projet (0,3 mm) mais dans les capacités courantes des fabricants 4 couches. Il faut le vérifier auprès du fabricant choisi.
- **Points de test :** 7 sur 164 équipotentielles. C'est suffisant pour les rails, mais il n'y en a aucun sur l'UART ni sur STEP/DIR.
- **DRC (rappel) :** 0 piste non connectée et 0 écart avec le schéma. Il reste 28 défauts de sérigraphie en bord de carte : 26 à nettoyer, et 2 qui viennent du corps de J103, au ras du bord par conception.
- **Ajouts du port USB :** les signaux BOOT0, NRST et VBUS_USB passent sur In2, ce qui ajoute de fines fentes dans les plans d'alimentation (BOOT0/NRST traversent la zone +12V_MOT à y ≈ 78 mm ; VBUS_USB suit les frontières entre zones). D6 est à 0,5 mm de la fente CSI (PM-002). Ses pastilles et celle de C103 couvrent chacune un via (VP-001).
- **Annotations de connecteurs (sérigraphie dessus, 0,8 à 1,0 mm).** Elles sont regroupées dans un groupe PCB et ne touchent aucun pad, aucun corps de composant ni aucune autre sérigraphie (la DRC ne change pas).
  - Fins de course : ENDSTOP X-MIN, X-MAX, Y-MIN, Y-MAX. Entrées : PS1 à PS4. Brochage capteur : « 1=V+ 2=G 3=S ».
  - JP601 : « VCAPT 1=12V 3=3V3 ». **Attention : VCAPT peut valoir 12 V** sur les connecteurs capteurs.
  - Puissance et sorties : 12V IN (avec « + »), E-STOP, FAN, 5V/12V, LED 1=+, POINCON 1 et 2 (1=+), MOTEUR X et Y.
  - Programmation : USB-C PROG, BOOT0, RESET, SWD, WP.
  - Le JST du ventilateur n'a pas la place d'un « + » : sa broche 1 est le +.

## Faux positifs et décisions du relecteur

- **RS-001** (+5V_PI, VCC_SEL, VCC_SENS, VIN_FUSED et VIN_RAW « sans source ») : ces rails sont alimentés à travers Q2, JP601/F601, F1 et J1. L'analyseur ne reconnaît pas un MOSFET ou un fusible comme source. Ajouter des PWR_FLAG ferait taire ces messages.
- **VD-001 C304, C404** (16 V sur +12V_MOT) : ces condensateurs sont montés entre VCP et VS, et ne voient donc qu'environ 5 V (pompe de charge). La marge est largement suffisante.
- **DS-002** « pas de dossier de fiches » : l'analyseur cherche `datasheets/`, alors que les fiches sont dans `documentation/` et ont été utilisées pour la revue.
- **SJ-DET** (JP101 et JP601 ouverts par défaut) : c'est voulu.
- **RS-001 VBUS_USB** : la source est le connecteur USB-C J103, à travers F101.
- **UC-001** « pas de découplage sur VBUS de J103 » : C114 (100 nF) est placé juste après le fusible F101, ce qui est le montage habituel.
- **RP-001 /MCU/NRST** : signal lent (reset), le retour par le plan de masse In1 voisin suffit.
- **CK-003, GP-001 FAN_V, IO-001 J601** : voir la section CEM.

## Analyses non réalisées et limites

- **Simulation SPICE non réalisée** : aucun simulateur n'est installé (ngspice, LTspice et Xyce ont été cherchés).
- **Audit de cycle de vie non réalisé** : il n'y a pas de clés API de distributeur, et moins de 50 % des références ont un numéro fabricant.
- **Analyse des Gerber non réalisée** : aucun fichier de fabrication n'a encore été généré.
- **Comparaison avec la revue précédente** (`diff_analysis.py`) : 3 constats nouveaux (USB du STM32, charge de D6, paire D+/D−). Le constat TMC2209 a été réécrit sur les nouveaux noms d'équipotentielles. Les 13 autres sont inchangés.
- **Fiches manquantes**, donc vérification **en cohérence seulement** pour :
  - Murata GRM32ER71E226KE15L : capacité effective sous tension continue estimée, non lue ;
  - Murata BLM18PG221SN1D : courant admissible de FB101 non vérifié ;
  - Phoenix MSTB 2,5/2-GF (J1, J601) : calibre de 12 A tiré d'une recherche, pas de la fiche ;
  - JST XH et JST VH : valeurs typiques de 3 A et 10 A ;
  - USBLC6-2SC6 (U103), HRO TYPE-C-31-M-12 (J103), C&K PTS810 (SW101, SW102) et Bourns MF-NSMF050 (F101) : brochage et empreintes repris des bibliothèques KiCad, non relus contre la fiche.
- **Vérifications partielles :**
  - STM32G431CB : je n'ai pas fait la vérification broche par broche contre la fiche (découplage VDD/VDDA, niveau d'attaque du HSE, broches tolérantes 5 V).
  - CSD17578Q5A : les pertes n'ont pas été chiffrées.
  - Keystone 3568 : le plan est surtout une image.
  - Passifs génériques : en cohérence seulement.
- **Courants inconnus**, à fournir pour valider les sorties et le ventilateur : courant nominal des moteurs, courant des électro-aimants et courant du ventilateur.
