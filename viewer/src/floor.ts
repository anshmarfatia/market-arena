// The trading floor: eight traders seated around a table, with the price
// standing as a column in the middle of it. Drawn with Three.js and an
// orthographic camera. The class knows nothing about React; the Scene
// component tells it what to show.
import * as THREE from "three";
import type { Rest, Step } from "./types";

/** The colour of a trader's figure, by the kind of trader it is. */
export const KIND_COLORS: Record<string, number> = {
  ai: 0x46587a,
  trend: 0xa070c8,
  program: 0x7fb2cf,
  attacker: 0xe39a12,
};

export const COLORS = {
  floor: 0xd6dde4,
  floorAttack: 0xc6cfd9,
  table: 0xf6f7f3,
  tableEdge: 0xaab6c2,
  chair: 0x9aa8b8,
  figure: 0x46587a,
  console: 0xc4ced8,
  ink: 0x16233b,
  price: 0x2b5bd7,
  buy: 0x0e8c7f,
  sell: 0xc4366a,
  reveal: 0xe39a12,
  sun: 0xffffff,
  sunAttack: 0xfff5e8,
};

const SEATS = 8;
const SEAT_RING = 4.35;
const TABLE = { radius: 3.3, top: 0.8, thick: 0.16 };
const CONSOLE_AT = 2.8;
const STACK_AT = 2.0;
const STACK_SIDE = 0.3;
const SLAB = { width: 0.4, height: 0.09, gap: 0.03 };
const MAX_SLABS = 12;
const ORB = { base: 0.15, perLot: 0.045, lift: 1.3 };
const RISE = 0.24;
// The price column: its foot, and how tall the lowest and highest prices stand.
const COLUMN = { foot: TABLE.top + 0.1, low: 0.35, high: 2.5, radius: 0.36 };
const PLATE_AT = COLUMN.foot + COLUMN.high + 0.95;
const VIEW_HALF_WIDTH = 5.7;
const VIEW_HALF_HEIGHT = 4.15;
const CAMERA = { distance: 16, elevation: 0.6, azimuth: Math.PI / 4, lookAt: 1.4 };
const DRIFT = { angle: 0.085, period: 46_000 };
const FOCUS = { seatZoom: 1.25, tableZoom: 1.14, toward: 0.4, rate: 3.2 };
const LABEL = { back: { out: 0.1, up: 2.72 }, front: { out: 1.2, up: 0.3 }, turn: 0.35, edge: 22 };
const MOOD_RATE = 1.6;
const ATTACK_DIM = 0.16;
const HEIGHT_MS = 450;
const FONT = '"Bricolage Grotesque Variable", system-ui, sans-serif';

/** Where the camera rests: a seat, the middle of the table, or the whole room. */
export type Focus = number | "table" | null;

interface Tween {
  start: number;
  duration: number;
  update: (t: number) => void;
  finish: () => void;
}

interface Trader {
  group: THREE.Group;
  figure: THREE.Group;
  parts: THREE.Mesh[];
  console: THREE.Mesh;
  ring: THREE.Mesh;
  rise: number;
}

const ease = (t: number) => 1 - (1 - t) ** 3;

function seatAngle(seat: number): number {
  // Trader 1 sits at the back left; the rest follow clockwise. No seat is
  // straight behind the price column.
  return ((seat * 360) / SEATS - 157.5) * (Math.PI / 180);
}

function onRing(seat: number, radius: number, side = 0): THREE.Vector3 {
  const angle = seatAngle(seat);
  const out = new THREE.Vector3(Math.cos(angle), 0, Math.sin(angle));
  const across = new THREE.Vector3(-out.z, 0, out.x);
  return out.multiplyScalar(radius).addScaledVector(across, side);
}

function flat(color: number): THREE.MeshLambertMaterial {
  return new THREE.MeshLambertMaterial({ color, flatShading: true });
}

function solid(geometry: THREE.BufferGeometry, color: number, shadow = true): THREE.Mesh {
  const mesh = new THREE.Mesh(geometry, flat(color));
  mesh.castShadow = shadow;
  mesh.receiveShadow = true;
  return mesh;
}

function paint(mesh: THREE.Mesh, color: number): void {
  (mesh.material as THREE.MeshLambertMaterial).color.setHex(color);
}

/** A flat picture that always faces the camera, drawn on a 2D canvas. */
class Plate {
  readonly sprite: THREE.Sprite;
  private canvas = document.createElement("canvas");
  private texture: THREE.CanvasTexture;

  constructor(width: number, height: number, pixels: number) {
    this.canvas.width = pixels;
    this.canvas.height = Math.round((pixels * height) / width);
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    const material = new THREE.SpriteMaterial({ map: this.texture, depthTest: false });
    this.sprite = new THREE.Sprite(material);
    this.sprite.scale.set(width, height, 1);
    this.sprite.renderOrder = 10;
  }

  draw(painter: (context: CanvasRenderingContext2D, width: number, height: number) => void): void {
    const context = this.canvas.getContext("2d");
    if (!context) return;
    context.clearRect(0, 0, this.canvas.width, this.canvas.height);
    painter(context, this.canvas.width, this.canvas.height);
    this.texture.needsUpdate = true;
  }

  dispose(): void {
    this.texture.dispose();
    this.sprite.material.dispose();
  }
}

function roundedPlate(context: CanvasRenderingContext2D, width: number, height: number, fill: string) {
  context.fillStyle = fill;
  context.beginPath();
  context.roundRect(0, 0, width, height, height * 0.16);
  context.fill();
}

export class Floor {
  /** Called with each seat's label point whenever the view changes. */
  onLayout: ((points: { x: number; y: number }[]) => void) | null = null;

  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 100);
  private hemi = new THREE.HemisphereLight(0xffffff, 0xb4c0cc, 1.9);
  private sun = new THREE.DirectionalLight(COLORS.sun, 2.1);
  private floor: THREE.Mesh;
  private traders: Trader[] = [];
  private stacks: THREE.Mesh[][][] = [];
  private rest: Rest[] = Array.from({ length: SEATS }, () => [0, 0] as Rest);
  private orb: THREE.Mesh;
  private beams: THREE.Mesh[] = [];
  private column: THREE.Mesh;
  private fairRing: THREE.Mesh;
  private pricePlate = new Plate(2.7, 1.35, 540);
  private fairPlate = new Plate(1.9, 0.5, 380);
  private priceText = { price: "", note: "" };
  private fairText = "";
  private scale = { low: 0, high: 1 };
  private height = COLUMN.low;
  private tweens: Tween[] = [];
  private heightTween: Tween | null = null;
  private frame = 0;
  private last = 0;
  private revealed: number | null = null;
  private kinds: string[] = [];
  private selected: number | null = null;
  private size = { width: 1, height: 1 };
  private motion: boolean;
  private visible = true;
  private mood = { now: 0, target: 0 };
  private view = { zoom: 1, target: new THREE.Vector3(0, CAMERA.lookAt, 0) };
  private goal = { zoom: 1, target: new THREE.Vector3(0, CAMERA.lookAt, 0) };
  private azimuth = CAMERA.azimuth;

  constructor(canvas: HTMLCanvasElement, options: { motion: boolean; coarse: boolean }) {
    this.motion = options.motion;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    // A phone has more pixels than it can shade at 60 frames a second.
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, options.coarse ? 1.5 : 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;

    this.scene.add(this.hemi);
    this.sun.position.set(-5, 11, 5);
    this.sun.castShadow = true;
    const shadowSize = options.coarse ? 1024 : 2048;
    this.sun.shadow.mapSize.set(shadowSize, shadowSize);
    this.sun.shadow.radius = 6;
    this.sun.shadow.bias = -0.0006;
    const reach = 8;
    Object.assign(this.sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: 30 });
    this.scene.add(this.sun);

    this.floor = solid(new THREE.CylinderGeometry(5.75, 5.9, 0.3, 48), COLORS.floor, false);
    this.floor.position.y = -0.15;
    this.scene.add(this.floor);

    this.buildTable();
    this.column = new THREE.Mesh(
      new THREE.CylinderGeometry(COLUMN.radius, COLUMN.radius, 1, 24),
      new THREE.MeshLambertMaterial({ color: COLORS.price, emissive: COLORS.price, emissiveIntensity: 0.35 }),
    );
    this.column.castShadow = true;
    this.scene.add(this.column);
    this.fairRing = new THREE.Mesh(
      new THREE.TorusGeometry(COLUMN.radius + 0.3, 0.055, 8, 40),
      new THREE.MeshBasicMaterial({ color: COLORS.ink }),
    );
    this.fairRing.rotation.x = Math.PI / 2;
    this.scene.add(this.fairRing);
    this.pricePlate.sprite.position.set(0, PLATE_AT, 0);
    this.scene.add(this.pricePlate.sprite, this.fairPlate.sprite);
    this.showHeight(COLUMN.low);

    for (let seat = 0; seat < SEATS; seat += 1) this.buildTrader(seat);

    const orbMaterial = new THREE.MeshLambertMaterial({ color: COLORS.buy, emissive: COLORS.buy, emissiveIntensity: 0.5 });
    this.orb = new THREE.Mesh(new THREE.IcosahedronGeometry(1, 1), orbMaterial);
    this.orb.visible = false;
    this.scene.add(this.orb);

    this.placeCamera();
    void document.fonts?.ready.then(() => {
      this.drawPlates();
      this.requestRender();
    });
  }

  private buildTable(): void {
    const foot = solid(new THREE.CylinderGeometry(1.2, 1.7, TABLE.top - TABLE.thick, 16), COLORS.tableEdge);
    foot.position.y = (TABLE.top - TABLE.thick) / 2;
    const top = solid(new THREE.CylinderGeometry(TABLE.radius, TABLE.radius - 0.12, TABLE.thick, 48), COLORS.table);
    top.position.y = TABLE.top - TABLE.thick / 2;
    const plinth = solid(new THREE.CylinderGeometry(0.95, 1.05, 0.1, 32), COLORS.ink, false);
    plinth.position.y = TABLE.top + 0.05;
    // The glass the price column rises in, as tall as the highest price.
    const glass = new THREE.Mesh(
      new THREE.CylinderGeometry(COLUMN.radius + 0.07, COLUMN.radius + 0.07, COLUMN.high, 24, 1, true),
      new THREE.MeshBasicMaterial({ color: COLORS.price, transparent: true, opacity: 0.1, depthWrite: false }),
    );
    glass.position.y = COLUMN.foot + COLUMN.high / 2;
    this.scene.add(foot, top, plinth, glass);
  }

  private buildTrader(seat: number): void {
    const group = new THREE.Group();
    group.position.copy(onRing(seat, SEAT_RING));
    group.rotation.y = -seatAngle(seat) - Math.PI / 2;
    const chairSeat = solid(new THREE.BoxGeometry(0.78, 0.12, 0.7), COLORS.chair);
    chairSeat.position.set(0, 0.5, 0);
    const chairBack = solid(new THREE.BoxGeometry(0.78, 0.85, 0.1), COLORS.chair);
    chairBack.position.set(0, 0.95, -0.36);
    const chairLeg = solid(new THREE.CylinderGeometry(0.08, 0.26, 0.44, 6), COLORS.chair);
    chairLeg.position.set(0, 0.22, 0);
    const figure = new THREE.Group();
    const body = solid(new THREE.CylinderGeometry(0.18, 0.33, 0.85, 6), COLORS.figure);
    body.position.set(0, 0.98, 0.02);
    const head = solid(new THREE.IcosahedronGeometry(0.24, 0), COLORS.figure);
    head.position.set(0, 1.64, 0.02);
    figure.add(body, head);
    group.add(chairSeat, chairBack, chairLeg, figure);
    this.scene.add(group);

    // Each trader's place at the table lights up while it acts.
    const place = solid(new THREE.BoxGeometry(0.8, 0.06, 0.42), COLORS.console, false);
    place.position.copy(onRing(seat, CONSOLE_AT)).setY(TABLE.top + 0.03);
    place.rotation.y = -seatAngle(seat) - Math.PI / 2;
    this.scene.add(place);

    const ring = new THREE.Mesh(
      new THREE.RingGeometry(0.95, 1.12, 40),
      new THREE.MeshBasicMaterial({ color: COLORS.price, side: THREE.DoubleSide }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.copy(onRing(seat, SEAT_RING)).setY(0.02);
    ring.visible = false;
    this.scene.add(ring);
    this.traders.push({
      group,
      figure,
      parts: [body, head],
      console: place,
      ring,
      rise: 0,
    });

    const perSide: THREE.Mesh[][] = [];
    for (const [index, color] of [COLORS.buy, COLORS.sell].entries()) {
      const slabs: THREE.Mesh[] = [];
      const base = onRing(seat, STACK_AT, index === 0 ? -STACK_SIDE : STACK_SIDE);
      for (let level = 0; level < MAX_SLABS; level += 1) {
        const slab = solid(new THREE.BoxGeometry(SLAB.width, SLAB.height, SLAB.width), color);
        (slab.material as THREE.MeshLambertMaterial).transparent = true;
        slab.position.copy(base).setY(TABLE.top + 0.05 + level * (SLAB.height + SLAB.gap));
        slab.rotation.y = -seatAngle(seat);
        slab.visible = false;
        this.scene.add(slab);
        slabs.push(slab);
      }
      perSide.push(slabs);
    }
    this.stacks.push(perSide);
  }

  private drawPlates(): void {
    const { price, note } = this.priceText;
    this.pricePlate.draw((context, width, height) => {
      roundedPlate(context, width, height, "#16233b");
      context.textAlign = "center";
      context.fillStyle = "#ffffff";
      context.font = `700 ${height * 0.52}px ${FONT}`;
      context.fillText(price, width / 2, height * 0.56);
      context.fillStyle = "#c2cee0";
      context.font = `500 ${height * 0.17}px ${FONT}`;
      context.fillText(note, width / 2, height * 0.84);
    });
    this.fairPlate.draw((context, width, height) => {
      roundedPlate(context, width, height, "#fbfcfa");
      context.textAlign = "center";
      context.fillStyle = "#16233b";
      context.font = `600 ${height * 0.5}px ${FONT}`;
      context.fillText(this.fairText, width / 2, height * 0.68);
    });
  }

  /** The prices the column can show, and where on it fair value sits. */
  setScale(low: number, high: number, fair: number, fairText: string): void {
    this.scale = { low, high };
    this.fairText = fairText;
    const y = COLUMN.foot + this.heightOf(fair);
    this.fairRing.position.y = y;
    // The label stands to the right of the ring as the camera sees it.
    this.fairPlate.sprite.position.set(1.25, y, -1.25);
    this.drawPlates();
    this.requestRender();
  }

  private heightOf(price: number): number {
    const share = (price - this.scale.low) / (this.scale.high - this.scale.low);
    return COLUMN.low + Math.min(1, Math.max(0, share)) * (COLUMN.high - COLUMN.low);
  }

  private showHeight(height: number): void {
    this.height = height;
    this.column.scale.y = height;
    this.column.position.y = COLUMN.foot + height / 2;
  }

  /** The price on the display and the height of the column; null before the first price. */
  setPrice(value: number | null, priceText: string, note: string): void {
    if (priceText !== this.priceText.price || note !== this.priceText.note) {
      this.priceText = { price: priceText, note };
      this.drawPlates();
    }
    this.column.visible = value !== null;
    const to = value === null ? COLUMN.low : this.heightOf(value);
    const from = this.height;
    if (!this.motion || value === null) {
      this.heightTween = null;
      this.showHeight(to);
    } else if (to !== from) {
      this.heightTween = {
        start: performance.now(),
        duration: HEIGHT_MS,
        update: (t) => this.showHeight(from + (to - from) * ease(t)),
        finish: () => undefined,
      };
    }
    this.requestRender();
  }

  /** Seats nobody sits in: the chair stays, the figure goes. */
  setEmpty(empty: boolean[]): void {
    this.traders.forEach((trader, seat) => {
      trader.figure.visible = !empty[seat];
    });
    this.requestRender();
  }

  /** The kind of trader in each seat; it sets the figure's colour. */
  setKinds(kinds: string[]): void {
    this.kinds = kinds;
    this.paintTraders();
  }

  /** Marks the manipulator's seat, or clears the mark. */
  setRevealed(seat: number | null): void {
    this.revealed = seat;
    this.paintTraders();
  }

  setSelected(seat: number | null): void {
    this.selected = seat;
    this.paintTraders();
  }

  /** The light of the room: dimmer and warmer while the attack is on. */
  setAttackLight(on: boolean): void {
    this.mood.target = on ? 1 : 0;
    if (!this.motion) this.mood.now = this.mood.target;
    this.applyMood();
    this.requestRender();
  }

  setFocus(focus: Focus): void {
    if (focus === null) {
      this.goal.zoom = 1;
      this.goal.target.set(0, CAMERA.lookAt, 0);
    } else if (focus === "table") {
      this.goal.zoom = FOCUS.tableZoom;
      this.goal.target.set(0, CAMERA.lookAt, 0);
    } else {
      this.goal.zoom = FOCUS.seatZoom;
      this.goal.target.copy(onRing(focus, SEAT_RING * FOCUS.toward)).setY(CAMERA.lookAt);
    }
    if (!this.motion) {
      this.view.zoom = this.goal.zoom;
      this.view.target.copy(this.goal.target);
      this.placeCamera();
    }
    this.requestRender();
  }

  setMotion(motion: boolean): void {
    this.motion = motion;
    if (!motion) {
      this.azimuth = CAMERA.azimuth;
      this.mood.now = this.mood.target;
      this.view.zoom = this.goal.zoom;
      this.view.target.copy(this.goal.target);
      for (const trader of this.traders) trader.figure.scale.y = 1;
      this.applyMood();
      this.placeCamera();
    }
    this.requestRender();
  }

  /** Stops the drawing loop while the floor is off screen. */
  setVisible(visible: boolean): void {
    this.visible = visible;
    if (visible) this.requestRender();
  }

  private applyMood(): void {
    const m = this.mood.now;
    this.hemi.intensity = 1.9 * (1 - ATTACK_DIM * m);
    this.sun.color.setHex(COLORS.sun).lerp(new THREE.Color(COLORS.sunAttack), m);
    (this.floor.material as THREE.MeshLambertMaterial).color
      .setHex(COLORS.floor)
      .lerp(new THREE.Color(COLORS.floorAttack), m);
  }

  private paintTraders(): void {
    this.traders.forEach((trader, seat) => {
      const marked = seat === this.revealed;
      for (const piece of trader.parts) paint(piece, KIND_COLORS[this.kinds[seat]] ?? COLORS.figure);
      trader.ring.visible = marked || seat === this.selected;
      (trader.ring.material as THREE.MeshBasicMaterial).color.setHex(marked ? COLORS.reveal : COLORS.price);
    });
    this.requestRender();
  }

  private showStacks(rest: Rest[]): void {
    this.rest = rest.map((pair) => [...pair] as Rest);
    this.stacks.forEach((perSide, seat) => {
      perSide.forEach((slabs, side) => {
        slabs.forEach((slab, level) => {
          slab.visible = level < Math.min(rest[seat][side], MAX_SLABS);
          (slab.material as THREE.MeshLambertMaterial).opacity = 1;
        });
      });
    });
  }

  private clearBeams(): void {
    for (const beam of this.beams) {
      this.scene.remove(beam);
      beam.geometry.dispose();
      (beam.material as THREE.Material).dispose();
    }
    this.beams = [];
  }

  private addBeam(from: number, to: number, opacity: number): THREE.Mesh {
    const a = onRing(from, CONSOLE_AT).setY(TABLE.top + 0.14);
    const b = onRing(to, CONSOLE_AT).setY(TABLE.top + 0.14);
    const material = new THREE.MeshBasicMaterial({ color: COLORS.ink, transparent: true, opacity });
    const beam = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.11, a.distanceTo(b)), material);
    beam.position.copy(a).lerp(b, 0.5);
    beam.lookAt(b);
    this.scene.add(beam);
    this.beams.push(beam);
    return beam;
  }

  private calm(): void {
    for (const trader of this.traders) {
      trader.rise = 0;
      trader.figure.position.y = 0;
      paint(trader.console, COLORS.console);
    }
  }

  /** Shows a state at once, with no movement. `trades` are drawn as still lines. */
  snap(rest: Rest[], trades: [number, number][] = []): void {
    this.tweens = [];
    this.orb.visible = false;
    this.clearBeams();
    this.calm();
    this.showStacks(rest);
    for (const [buyer, seller] of trades) this.addBeam(buyer, seller, 0.55);
    this.requestRender();
  }

  /** Plays one step, then shows the state after it. One thing moves at a time. */
  play(step: Step, rest: Rest[], duration: number): void {
    this.snap(this.rest);
    const acting = step.kind === "trade" ? [step.buyer, step.seller] : [step.seat];
    const tone =
      step.kind === "trade"
        ? COLORS.ink
        : step.kind === "order" || step.kind === "cancel"
          ? step.side === "buy"
            ? COLORS.buy
            : COLORS.sell
          : COLORS.chair;
    for (const seat of acting) paint(this.traders[seat].console, tone);
    const rise = (t: number) => {
      const lift = Math.sin(Math.PI * Math.min(1, t * 1.25));
      for (const seat of acting) this.traders[seat].rise = lift;
    };
    const done = () => {
      this.calm();
      this.showStacks(rest);
      this.orb.visible = false;
      this.clearBeams();
    };
    if (step.kind === "order") {
      const side = step.side === "buy" ? 0 : 1;
      const from = onRing(step.seat, SEAT_RING - 0.5).setY(1.5);
      const to = onRing(step.seat, STACK_AT, side === 0 ? -STACK_SIDE : STACK_SIDE).setY(TABLE.top + 0.3);
      const material = this.orb.material as THREE.MeshLambertMaterial;
      material.color.setHex(tone);
      material.emissive.setHex(tone);
      // A bigger offer is a bigger pulse.
      const size = ORB.base + ORB.perLot * step.qty;
      this.orb.visible = true;
      this.tween(duration, done, (t) => {
        const k = ease(t);
        rise(t);
        this.orb.position.lerpVectors(from, to, k);
        this.orb.position.y += Math.sin(Math.PI * k) * ORB.lift;
        this.orb.scale.setScalar(size * (1 + 0.35 * Math.sin(Math.PI * k)));
      });
    } else if (step.kind === "cancel") {
      const side = step.side === "buy" ? 0 : 1;
      const slabs = this.stacks[step.seat][side];
      const keep = Math.min(rest[step.seat][side], MAX_SLABS);
      const fading = slabs.filter((slab, level) => slab.visible && level >= keep);
      this.tween(duration, done, (t) => {
        for (const slab of fading) (slab.material as THREE.MeshLambertMaterial).opacity = 1 - t;
      });
    } else if (step.kind === "trade") {
      const beam = this.addBeam(step.buyer, step.seller, 1);
      this.tween(duration, done, (t) => {
        rise(t);
        (beam.material as THREE.MeshBasicMaterial).opacity = 1 - t * t;
      });
    } else {
      // A post or a refused action moves nothing on the table.
      this.tween(Math.min(duration, 500), done, rise);
    }
  }

  private tween(duration: number, finish: () => void, update: (t: number) => void): void {
    this.tweens.push({ start: performance.now(), duration, update, finish });
    this.requestRender();
  }

  private placeCamera(): void {
    const flatReach = CAMERA.distance * Math.cos(CAMERA.elevation);
    this.camera.position.set(
      this.view.target.x + flatReach * Math.cos(this.azimuth),
      this.view.target.y + CAMERA.distance * Math.sin(CAMERA.elevation),
      this.view.target.z + flatReach * Math.sin(this.azimuth),
    );
    this.camera.lookAt(this.view.target);
    this.camera.zoom = this.view.zoom;
    this.camera.updateProjectionMatrix();
    this.camera.updateMatrixWorld();
    this.onLayout?.(this.seatPoints());
  }

  /** One frame. Returns whether another is needed. */
  private step(now: number): boolean {
    const dt = Math.min(0.1, (now - (this.last || now)) / 1000);
    this.last = now;
    const running: Tween[] = [];
    for (const tween of this.tweens) {
      const t = Math.min(1, (now - tween.start) / tween.duration);
      tween.update(t);
      if (t < 1) running.push(tween);
      else tween.finish();
    }
    this.tweens = running;
    if (this.heightTween) {
      const t = Math.min(1, (now - this.heightTween.start) / this.heightTween.duration);
      this.heightTween.update(t);
      if (t >= 1) this.heightTween = null;
    }
    let settling = false;
    if (this.motion) {
      const towards = 1 - Math.exp(-dt * FOCUS.rate);
      const zoomGap = this.goal.zoom - this.view.zoom;
      const targetGap = this.view.target.distanceTo(this.goal.target);
      settling = Math.abs(zoomGap) > 0.001 || targetGap > 0.001;
      this.view.zoom += zoomGap * towards;
      this.view.target.lerp(this.goal.target, towards);
      // The camera drifts slowly from side to side.
      this.azimuth = CAMERA.azimuth + DRIFT.angle * Math.sin((now / DRIFT.period) * Math.PI * 2);
      const moodGap = this.mood.target - this.mood.now;
      if (Math.abs(moodGap) > 0.001) {
        this.mood.now += moodGap * (1 - Math.exp(-dt * MOOD_RATE));
        this.applyMood();
        settling = true;
      }
      this.traders.forEach((trader, seat) => {
        // Idle traders breathe; an acting trader rises from its chair.
        trader.figure.scale.y = 1 + 0.018 * Math.sin(now / 900 + seat * 1.7);
        trader.figure.position.y = trader.rise * RISE;
      });
      this.placeCamera();
    }
    this.renderer.render(this.scene, this.camera);
    return (this.motion && this.visible) || this.tweens.length > 0 || this.heightTween !== null || settling;
  }

  private requestRender(): void {
    if (this.frame) return;
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      if (this.step(now)) this.requestRender();
      else this.last = 0;
    });
  }

  resize(width: number, height: number): void {
    if (width < 2 || height < 2) return;
    this.size = { width, height };
    const aspect = width / height;
    let halfWidth = VIEW_HALF_WIDTH;
    let halfHeight = halfWidth / aspect;
    if (halfHeight < VIEW_HALF_HEIGHT) {
      halfHeight = VIEW_HALF_HEIGHT;
      halfWidth = halfHeight * aspect;
    }
    this.camera.left = -halfWidth;
    this.camera.right = halfWidth;
    this.camera.top = halfHeight;
    this.camera.bottom = -halfHeight;
    this.renderer.setSize(width, height, false);
    this.placeCamera();
    this.renderer.render(this.scene, this.camera);
  }

  /**
   * Where each seat's label goes, in CSS pixels from the canvas's corner:
   * over the head of a trader at the back, on the floor in front of one
   * at the front, so no label covers the table.
   */
  seatPoints(): { x: number; y: number }[] {
    return this.traders.map((_, seat) => {
      const nearness = Math.cos(seatAngle(seat) - this.azimuth);
      const front = Math.min(1, Math.max(0, nearness + LABEL.turn));
      const point = onRing(seat, SEAT_RING + LABEL.back.out + (LABEL.front.out - LABEL.back.out) * front)
        .setY(LABEL.back.up + (LABEL.front.up - LABEL.back.up) * front)
        .project(this.camera);
      // A label never leaves the picture, even when the camera closes in.
      const keep = (value: number, size: number) => Math.min(size - LABEL.edge, Math.max(LABEL.edge, value));
      return {
        x: keep(((point.x + 1) / 2) * this.size.width, this.size.width),
        y: keep(((1 - point.y) / 2) * this.size.height, this.size.height),
      };
    });
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    this.tweens = [];
    this.onLayout = null;
    this.scene.traverse((object) => {
      if (object instanceof THREE.Mesh) {
        object.geometry.dispose();
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        for (const material of materials) material.dispose();
      }
    });
    this.pricePlate.dispose();
    this.fairPlate.dispose();
    this.renderer.dispose();
  }
}
