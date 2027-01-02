// 静态山水只画一次，轮询和切换回合不会重绘。
function paintLake(canvas) {
  const c = canvas.getContext("2d", {alpha: false});
  let seed = 539;
  function random() {
    seed = Math.imul(1664525, seed) + 1013904223 | 0;
    return (seed >>> 0) / 4294967296;
  }
  function wash(y, h, ...colors) {
    const paint = c.createLinearGradient(0, y, 0, y + h);
    colors.forEach((color, i) => paint.addColorStop(i / (colors.length - 1), color));
    return paint;
  }
  function oval(x, y, w, h, color) {
    c.fillStyle = color;
    c.beginPath();
    c.ellipse(x, y, w, h, 0, 0, 7);
    c.fill();
  }
  function glow(x, y, r, color) {
    const paint = c.createRadialGradient(x, y, 0, x, y, r);
    paint.addColorStop(0, color);
    paint.addColorStop(1, color.slice(0, 7) + "00");
    oval(x, y, r, r, paint);
  }
  function line(color, width, x, y, a, b) {
    c.strokeStyle = color;
    c.lineWidth = width;
    c.beginPath();
    c.moveTo(x, y);
    c.lineTo(a, b);
    c.stroke();
  }
  function shape(color, path) {
    c.fillStyle = color;
    c.fill(new Path2D(path));
  }
  // 松树的枝干与针叶。
  function pine(x, y, height, color) {
    const lean = (random() - 0.5) * 0.35;
    line(color, 0.024 * height, x, y, x + height * lean, y - height);
    for (let i = 0; i < 12; i++) {
      const h = height * (1 - i / 16);
      const a = x + h * lean;
      const b = y - h;
      const dx = (i % 2 ? 1 : -1) * height * (0.05 + i * 0.022) * (random() + 0.45);
      line(color, height * 0.014, a, b + height * 0.07, a + dx, b);
      for (let j = 0; j < 18; j++) {
        oval(a + dx * random(), b + height * (random() - 0.5) * 0.096,
          height * (random() + 0.3) * 0.06, height * 0.023, color);
      }
    }
  }
  function ridge(bottom, points, ink, haze, trees) {
    const edge = [];
    function crag(x, y, w, v) {
      if (w < 2) { edge.push([x, y]); return; }
      const bend = (random() - 0.5) * Math.pow(w, 0.68) * 2.5;
      crag(x, y, w / 2, v / 2 + bend);
      crag(x + w / 2, y + v / 2 + bend, w / 2, v / 2 - bend);
    }
    const span = 1920 / (points.length - 1);
    points.slice(1).forEach((v, i) => crag(i * span, points[i], span, v - points[i]));
    c.fillStyle = wash(Math.min(...points), bottom - Math.min(...points), ink, haze);
    c.beginPath();
    c.moveTo(-1, bottom);
    for (const [x, y] of edge) c.lineTo(x, y);
    c.lineTo(1922, bottom);
    c.fill();
    for (const [x, y] of edge) {
      if (y > bottom) continue;
      const h = (bottom - y) * random();
      line(random() > 0.48 ? "#08172310" : "#c8ebde09", random() * 5, x, y, x - h / 4, y + h);
      if (trees && random() < 0.05) pine(x, y + 3, trees * (0.4 + random()), ink);
    }
  }
  function tower(x, y, scale, floors) {
    c.save();
    c.translate(x, y);
    c.scale(scale, scale);
    for (let i = 0; i < floors; i++) {
      const top = i === floors - 1;
      c.fillStyle = "#122328";
      c.fillRect(-46, -48, 92, 50);
      for (let k = -4; k <= 4; k++) {
        c.fillStyle = wash(-30, 21, "#985124", "#ffd280", "#d58037");
        c.fillRect(k * 9 - 3, -31, 6, 21);
        line("#572b12", 1.5, k * 9 - 4, -24, k * 9 + 4, -24);
      }
      for (let k = -6; k <= 6; k++) line("#102125", 3, k * 9, 0, k * 9, -13);
      line("#172427", 4, -60, -13, 60, -13);
      line("#0c181e", 7, -61, 0, 61, 0);
      glow(0, -17, 67, "#ef952b57");
      if (top) {
        shape("#0d1a1b", "M-60 -38 Q-8 -70 0 -112 Q8 -70 60 -38Z");
        line("#122026", 2, 0, -125, 0, -96);
        oval(0, -112, 4, 7, "#0d1a1b");
      }
      for (const side of [-1, 1]) {
        c.save();
        c.scale(side, 1);
        shape("#0b1a1f", "M-1 -60 Q59 -34 85 -64 Q80 -49 57 -38 L-1 -35Z");
        line("#daac6d", 1.2, 5, -39, 61, -41);
        line("#172328", 2, 64, -46, 64, -20);
        glow(64, -25, 28, "#ffa432aa");
        oval(64, -25, 4, 7, "#ffb84b");
        c.restore();
      }
      c.translate(0, -51);
      c.scale(0.84, 0.89);
    }
    c.restore();
  }
  c.fillStyle = wash(0, 628, "#081929", "#235164", "#8fb5b2", "#ecd09c");
  c.fillRect(0, 0, 1920, 1080);
  glow(1542, 245, 348, "#ffe5af90");
  oval(1542, 245, 96, 96, wash(150, 200, "#fff8d9", "#efd39d"));
  for (let i = 0; i < 420; i++) {
    oval(random() * 1920, random() * 235, 1.2 * random(), 1, "#ffefbe78");
    oval(random() * 1920, 170 + random() * 290, random() * 280, random() * 8, "#ebf4d80b");
  }
  ridge(609, [149,360,243,442,341,226,330,470,289,404,465,289,168], "#376777", "#cfdbc4");
  ridge(615, [378,438,351,495,425,503,343,475,519,479,374,501,455,302,399], "#21495a", "#adc8ba", 12);
  ridge(616, [168,287,503,565,501,584,552,493,526,454,552,565,431,343,192], "#14313e", "#69938f", 22);
  tower(1709, 488, 0.59, 5);
  ridge(605, [251,403,508,583,631,655,629,666,590,514,483,327], "#132c34", "#345965", 23);
  c.fillStyle = wash(588, 492, "#80a6a3", "#284d59", "#142d38", "#08181f");
  c.fillRect(0, 588, 1920, 492);
  for (let i = 0; i < 5300; i++) {
    const y = random() ** 2;
    const x = random() * 1920;
    const lit = Math.abs(x - 1542) < random() * (120 + 140 * y);
    oval(x, 589 + y * 447, 1 + random() * (12 + 54 * y), random() * 1.8,
      lit ? "#ffe2a55c" : random() < 0.5 ? "#06172024" : "#beedee20");
  }
  for (let i = 0; i < 10; i++) {
    const x = 1330 + random() * 200;
    const y = 219 + i * 10 + random() * 38;
    const s = 4 + random() * 12;
    shape("#142d38", "M" + x + " " + y + "q-4 -9 -" + s + " -7q7 3 12 12q4 -9 16 -10q-12 -3 -16 5");
  }
  tower(262, 530, 1.2, 3);
  tower(103, 487, 0.86, 2);
  ridge(656, [485,516,545,624,669,733,799,780,795,854,851,833,819,800,723,548,439], "#0b2027", "#0b222b", 38);
  pine(51, 587, 295, "#081a20");
  pine(145, 587, 170, "#081a20");
  pine(1849, 664, 247, "#091b22");
  for (let i = 0; i < 52; i++) {
    const x = 306 + random() * 88;
    oval(x, 650 + random() * 74, random() * 16, 1.4, "#efae674f");
  }
  // 渔舟与灯影
  shape("#0a1b22", "M1425 658 Q1502 669 1570 655 L1543 673 H1450Z M1503 662 Q1515 612 1548 661Z");
  line("#0b1e23", 2.5, 1468, 630, 1431, 681);
  shape("#0b1e23", "M1450 662 L1464 635 L1460 628 L1472 627 L1471 637 L1485 663Z M1447 629 L1465 618 L1480 629Z");
  glow(1504, 651, 35, "#ffae35b8");
  oval(1504, 651, 4, 6, "#ffde87");
  for (let i = 0; i < 44; i++) oval(1499 + random() * 13, 674 + random() * 50, random() * 9, 1, "#ffe09a70");
  // 细粒宣纸纹理
  const paper = c.getImageData(0, 0, 1920, 1080);
  for (let i = 0; i < paper.data.length; i += 4) {
    const tint = (random() - 0.5) * 13;
    for (let k = i; k < i + 3; k++) paper.data[k] += tint;
  }
  c.putImageData(paper, 0, 0);
}

// 侠客剪影与座次对应，不表示玩家选了某个角色或阵营。
function portrait(seat) {
  const robes = [
    "M-8 151Q4 113 29 96L42 78 72 81Q116 106 140 95L112 112 132 135 75 163Z",
    "M8 169Q9 121 33 94L47 78 66 76Q69 92 90 93L120 123 106 173Z",
    "M1 158L9 98 25 95 18 82 45 87 65 77 87 88 117 76 111 93 103 95 130 152Z",
    "M6 172Q11 103 33 95L56 76 75 82Q105 115 133 116L109 123 119 165Z"
  ];
  const crowns = [
    "M38 68L-3 76 27 56 60 33 101 44 125 48 67 62Z M57 40L61 23 72 25 74 38Z",
    "M38 71Q29 42 53 41Q74 17 81 42Q80 70 117 51Q114 74 86 69Q111 92 131 69Q112 114 65 73Z M42 51L16 24 65 47 103 21 94 32 66 51Z",
    "M35 64Q32 39 58 37L68 18 76 38Q95 49 92 84L109 88 69 95 67 57 34 73Z M62 38Q28 12 71 8Q113 15 133 2Q107 27 77 20Q41 15 62 38Z",
    "M37 69Q25 48 44 41L55 11 81 23 73 47 89 81 70 78 55 52Z M35 68Q41 85 32 109Q53 84 50 74Z"
  ];
  const colors = ["#52aba3", "#d95339", "#6888ac", "#d69b3f", "#8877ab", "#738459"];
  const i = seat % 4;
  const color = colors[seat % colors.length];
  return `<svg viewBox="0 0 120 158" aria-hidden="true" preserveAspectRatio="xMidYMid slice">
    <rect width="120" height="158" fill="#ebd7ad"/>
    <path fill="${color}" d="M0 0H120V50L94 40 86 29 56 36 28 54 12 44 0 55Z" opacity=".44"/>
    <circle cx="60" cy="57" r="41" fill="${color}"/>
    <path d="M0 66L20 81 42 59 80 93 120 57V158H0Z" fill="#243742" opacity=".42"/>
    <g transform="${i%2 ? "translate(120 0) scale(-1 1)" : ""}">
      <path d="M6 127L92 41 96 42 17 139Z M88 42L113 16 116 20 92 46Z M76 36L102 54 94 53Z" fill="#272628"/>
      <path d="M34 92L48 79 40 75 39 68 33 66 39 58Q39 35 65 42Q86 50 68 73L80 94Z" fill="#182028"/>
      <path d="${crowns[i]} ${robes[i]}" fill="#101922"/>
      <path d="M1 144L29 104 69 88 35 111 12 167Z M52 156L83 101 107 106 90 109Z M63 89L81 76Q106 99 137 74Q108 107 86 90Z" fill="${color}" opacity=".83"/>
      <path d="M24 135L38 107 72 88M52 140L82 92 106 105M42 69L46 76 58 72M68 88L42 86 29 99 69 89Z" fill="none" stroke="#e3bc74" stroke-width="1.2"/>
      <path d="M15 139L43 115 18 152M82 128L92 110 126 116Z" fill="#364248"/>
      <path d="M3 73L61 36 111 46 63 40Z M40 57L54 56 43 60Z" fill="#e1b561"/>
      <path d="M27 96L64 85 31 87Q7 63 -10 93Q12 81 27 96M31 91Q14 109 -4 102Q10 117 38 94Z" fill="${i===1 ? "#f8ce7d" : "#b8432c"}"/>
    </g></svg>`;
}

// 牌面与资源栏共用同一套图案，未知插件技能用折扇。
const motifs = {
  buy_knife: "M8 92L12 95 36 71 46 77 47 72 28 52 22 56 30 64Z M35 56L76 12 96 4Q84 30 43 65L40 61 81 20Z",
  buy_fish: "M14 65Q17 7 82 24Q90 71 47 80L62 98Q44 96 36 80L16 99 21 71Q61 69 73 37Q48 66 14 65Z M25 36L7 27Q42 4 60 18Z M61 30A5 5 0 1 0 71 30A5 5 0 1 0 61 30",
  buy_water: "M48 1Q55 23 76 45C118 113 -21 112 21 44Z M26 52Q18 85 53 83Q31 73 26 52Z",
  buy_blade: "M6 83L12 97 28 90 39 67 54 70 55 66 36 49 30 51 32 64Z M39 48L65 12 92 3 61 54 53 60ZM58 90L74 59 98 48 91 71 66 88Z",
  charge: "M56 0L10 60 44 56 26 99 91 33 56 40 72 0Z",
  discharge: "M59 2L17 50 46 49 16 94 80 33 55 37 69 5Z M74 63L95 49 81 66 91 66 58 98 77 71 67 73Z M13 8L19 30 24 23 30 37 27 12 21 20Z",
  kill: "M6 90L11 95 35 71 46 77 45 70 27 51 20 55 29 65Z M33 55L77 8 96 3Q85 31 42 66Z M92 93L97 87 72 63 79 55 72 51 53 73 58 77 65 70Z M56 57L62 49 69 55 62 66Z M35 48L7 21 1 3 46 38Z",
  freeze: "M49 0L69 19 50 72 30 24Z M11 31L22 23 45 80 19 68Z M61 60L81 28 96 31 82 68 56 83Z M8 74L38 85 80 80 55 98Z",
  roast_fish: "M53 98Q1 92 17 44Q21 64 33 57Q25 32 60 1Q49 33 70 44L81 29Q104 78 64 96Q80 80 57 58Q58 78 45 74Q38 84 53 98",
  eat_fish: "M5 47H95Q92 77 65 82L75 90H26L35 82Q9 75 5 47Z M32 43L74 0 80 4 38 43Z M56 43L96 16 99 22 64 43Z",
  defend: "M50 4Q76 19 91 16Q98 78 50 98Q3 74 9 16Q25 19 50 4Z M50 14L18 24Q18 71 50 87Q82 70 83 24Z M50 23L75 30Q75 60 50 77Z",
  worship: "M50 5Q80 42 50 70Q20 42 50 5 M45 77Q9 72 8 26Q28 34 30 47Z M55 77Q91 72 92 26Q72 34 70 47Z M1 68Q42 70 48 91Q20 97 1 68M99 68Q58 70 52 91Q80 97 99 68",
  reverse: "M12 47Q24 3 66 14L74 3 91 40 52 37 59 26Q33 19 12 47M88 53Q76 97 34 86L26 97 9 60 48 63 41 74Q67 81 88 53",
  black_hole: "M4 61C-2 7 68 -17 92 38C38 -16 4 67 52 73C33 72 21 69 18 41Z M96 39C102 93 32 117 8 62C62 116 96 33 48 27C68 28 79 31 82 59Z M32 50A18 18 0 1 0 68 50A18 18 0 1 0 32 50",
  wormhole: "M9 80Q-5 40 49 14Q3 45 9 80M89 20Q105 60 52 86Q94 55 89 20 M18 79C-6 51 62 -9 83 19C103 50 41 108 18 79M30 66C46 77 77 42 68 32Q38 25 30 66Z",
  quasar: "M50 0L58 33 84 17 68 44 100 50 65 58 80 84 58 67 50 100 43 67 18 83 33 58 0 51 35 43 15 16 43 33Z",
  deploy: "M42 46L7 44 5 35 10 16 19 35 41 37 46 5 53 0 58 42 92 38 99 46 57 54 62 88 53 98 47 57 14 87 2 89Z",
  cut: "M9 94Q28 28 78 4L17 88Z M39 97Q44 54 90 18L48 92Z M63 97Q61 85 95 46L69 91Z",
  spray: "M0 85Q24 78 32 46C43 -7 97 5 96 44Q79 27 65 40Q86 41 87 60C56 38 54 97 0 85 M5 71Q16 41 35 30Q22 46 22 61Z",
  parry: "M50 5L93 26Q89 78 50 98Q9 74 7 26Z M22 60L50 25 80 60 56 50 56 76 45 76 45 50Z",
  fan: "M15 65L1 28Q48 -12 99 28L87 66Q53 49 15 65M24 65L52 89 80 65 51 94Z M44 56L20 24 50 54 51 15 57 53 84 25 60 56Z"
};
function inkMark(id) {
  const alias = {knives:"buy_knife", electricity:"charge", fish:"buy_fish", water:"buy_water",
    ice_fish:"freeze", blade:"buy_blade", placed_blade:"deploy", mana:"quasar", fireball:"roast_fish", meditate:"worship"};
  const key = Object.hasOwn(alias, id) ? alias[id] : id;
  const path = Object.hasOwn(motifs, key) ? motifs[key] : motifs.fan;
  return `<svg class="mark" aria-hidden="true" viewBox="-3 -3 106 106"><path fill="currentColor" fill-rule="evenodd" d="${path}"/></svg>`;
}
