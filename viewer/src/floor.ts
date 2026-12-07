// The trading floor: eight desks around a price board, drawn with Three.js
// and an orthographic camera. The class knows nothing about React; the
// Scene component tells it what to show.
import * as THREE from "three";
import type { Rest, Step } from "./types";

export const COLORS = {
  floor: 0xd3dbe2,
  floorEdge: 0xbcc7d1,
  desk: 0xf6f7f3,
  figure: 0x60728a,
  board: 0x16233b,
  buy: 0x0e8c7f,
  sell: 0xc4366a,
  flash: 0x16233b,
  reveal: 0xe39a12,
  select: 0x2b5bd7,
};

const SEATS = 8;
const RING = 5.3;
const STACK_AT = 2.35;
const STACK_SIDE = 0.3;
const SLAB = { width: 0.44, height: 0.1, gap: 0.03 };
const MAX_SLABS = 12;
const TOKEN_LIFT = 1.5;
const VIEW_HALF_WIDTH = 7.4;
const VIEW_HALF_HEIGHT = 5.2;
// Moves the view up so the labels over the desks stay inside it.
const CAMERA_LIFT = 0.35;
const FONT = '"Bricolage Grotesque Variable", system-ui, sans-serif';

interface Tween {
  start: number;
  duration: number;
  update: (t: number) => void;
  finish: () => void;
}

const ease = (t: number) => 1 - (1 - t) ** 3;

function seatAngle(seat: number): number {
  // Trader 1 sits at the back left; the rest follow clockwise.
  return ((seat * 360) / SEATS - 135) * (Math.PI / 180);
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

export class Floor {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 100);
  private desks: THREE.Group[] = [];
  private deskParts: { desk: THREE.Mesh; figure: THREE.Mesh[] }[] = [];
  private rings: THREE.Mesh[] = [];
  private stacks: THREE.Mesh[][][] = [];
  private rest: Rest[] = Array.from({ length: SEATS }, () => [0, 0] as Rest);
  private token: THREE.Mesh;
  private beams: THREE.Mesh[] = [];
  private boardCanvas = document.createElement("canvas");
  private boardTexture: THREE.CanvasTexture;
  private boardText = { price: "", fair: "" };
  private tweens: Tween[] = [];
  private frame = 0;
  private revealed: number | null = null;
  private selected: number | null = null;
  private size = { width: 1, height: 1 };

  constructor(canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.camera.position.set(9, 8.2, 9);
    this.camera.lookAt(0, 0.5, 0);

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0xb4c0cc, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 1.6);
    sun.position.set(-4, 10, 6);
    this.scene.add(sun);

    const floor = new THREE.Mesh(new THREE.CylinderGeometry(7, 7.25, 0.3, SEATS), flat(COLORS.floor));
    floor.rotation.y = Math.PI / SEATS;
    floor.position.y = -0.15;
    this.scene.add(floor);
    const inner = new THREE.Mesh(
      new THREE.CylinderGeometry(3.1, 3.1, 0.04, SEATS),
      flat(COLORS.floorEdge),
    );
    inner.rotation.y = Math.PI / SEATS;
    inner.position.y = 0.02;
    this.scene.add(inner);

    this.boardCanvas.width = 512;
    this.boardCanvas.height = 300;
    this.boardTexture = new THREE.CanvasTexture(this.boardCanvas);
    this.boardTexture.colorSpace = THREE.SRGBColorSpace;
    this.buildBoard();
    for (let seat = 0; seat < SEATS; seat += 1) this.buildDesk(seat);

    this.token = new THREE.Mesh(new THREE.OctahedronGeometry(0.26, 0), flat(COLORS.buy));
    this.token.visible = false;
    this.scene.add(this.token);
    void document.fonts?.ready.then(() => this.drawBoard());
  }

  private buildBoard(): void {
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(1.2, 1.45, 0.5, SEATS), flat(0xaab6c2));
    plinth.position.y = 0.25;
    this.scene.add(plinth);
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.3, 1.1, 0.3), flat(COLORS.board));
    post.position.y = 1.0;
    this.scene.add(post);
    const face = new THREE.MeshBasicMaterial({ map: this.boardTexture });
    const edge = flat(COLORS.board);
    const slab = new THREE.Mesh(new THREE.BoxGeometry(3.0, 1.76, 0.22), [
      edge,
      edge,
      edge,
      edge,
      face,
      edge,
    ]);
    slab.position.y = 2.3;
    slab.rotation.y = Math.PI / 4;
    this.scene.add(slab);
  }

  private buildDesk(seat: number): void {
    const group = new THREE.Group();
    group.position.copy(onRing(seat, RING));
    group.rotation.y = -seatAngle(seat) - Math.PI / 2;
    const desk = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.5, 0.8), flat(COLORS.desk));
    desk.position.set(0, 0.25, 0);
    const body = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.32, 0.8, 6), flat(COLORS.figure));
    body.position.set(0, 0.4, -0.75);
    const head = new THREE.Mesh(new THREE.IcosahedronGeometry(0.22, 0), flat(COLORS.figure));
    head.position.set(0, 1.0, -0.75);
    group.add(desk, body, head);
    this.scene.add(group);
    this.desks.push(group);
    this.deskParts.push({ desk, figure: [body, head] });

    const ring = new THREE.Mesh(
      new THREE.RingGeometry(1.15, 1.32, SEATS * 2),
      new THREE.MeshBasicMaterial({ color: COLORS.select, side: THREE.DoubleSide }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.copy(onRing(seat, RING + 0.25)).setY(0.03);
    ring.visible = false;
    this.scene.add(ring);
    this.rings.push(ring);

    const perSide: THREE.Mesh[][] = [];
    for (const [index, color] of [COLORS.buy, COLORS.sell].entries()) {
      const slabs: THREE.Mesh[] = [];
      const base = onRing(seat, STACK_AT, index === 0 ? -STACK_SIDE : STACK_SIDE);
      for (let level = 0; level < MAX_SLABS; level += 1) {
        const material = flat(color);
        material.transparent = true;
        const slab = new THREE.Mesh(
          new THREE.BoxGeometry(SLAB.width, SLAB.height, SLAB.width),
          material,
        );
        slab.position.copy(base).setY(0.09 + level * (SLAB.height + SLAB.gap));
        slab.rotation.y = -seatAngle(seat);
        slab.visible = false;
        this.scene.add(slab);
        slabs.push(slab);
      }
      perSide.push(slabs);
    }
    this.stacks.push(perSide);
  }

  private drawBoard(): void {
    const context = this.boardCanvas.getContext("2d");
    if (!context) return;
    const { width, height } = this.boardCanvas;
    context.fillStyle = "#16233b";
    context.fillRect(0, 0, width, height);
    context.textAlign = "center";
    context.fillStyle = "#9fb0c8";
    context.font = `500 44px ${FONT}`;
    context.fillText("Price", width / 2, 62);
    context.fillStyle = "#ffffff";
    context.font = `700 128px ${FONT}`;
    context.fillText(this.boardText.price, width / 2, 186);
    context.fillStyle = "#9fb0c8";
    context.font = `500 40px ${FONT}`;
    context.fillText(this.boardText.fair, width / 2, 256);
    this.boardTexture.needsUpdate = true;
    this.requestRender();
  }

  setBoard(priceText: string, fairText: string): void {
    if (priceText === this.boardText.price && fairText === this.boardText.fair) return;
    this.boardText = { price: priceText, fair: fairText };
    this.drawBoard();
  }

  /** Marks the manipulator's desk, or clears the mark. */
  setRevealed(seat: number | null): void {
    this.revealed = seat;
    this.paintDesks();
  }

  setSelected(seat: number | null): void {
    this.selected = seat;
    this.paintDesks();
  }

  private paintDesks(): void {
    this.deskParts.forEach((parts, seat) => {
      const marked = seat === this.revealed;
      (parts.desk.material as THREE.MeshLambertMaterial).color.setHex(
        marked ? COLORS.reveal : COLORS.desk,
      );
      for (const piece of parts.figure) {
        (piece.material as THREE.MeshLambertMaterial).color.setHex(
          marked ? 0x8a5a00 : COLORS.figure,
        );
      }
      const ring = this.rings[seat];
      ring.visible = marked || seat === this.selected;
      (ring.material as THREE.MeshBasicMaterial).color.setHex(
        marked ? COLORS.reveal : COLORS.select,
      );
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
    const a = onRing(from, RING - 0.6).setY(0.7);
    const b = onRing(to, RING - 0.6).setY(0.7);
    const material = new THREE.MeshBasicMaterial({
      color: COLORS.flash,
      transparent: true,
      opacity,
    });
    const beam = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.12, a.distanceTo(b)), material);
    beam.position.copy(a).lerp(b, 0.5);
    beam.lookAt(b);
    this.scene.add(beam);
    this.beams.push(beam);
    return beam;
  }

  /** Shows a state at once, with no movement. `trades` are drawn as still lines. */
  snap(rest: Rest[], trades: [number, number][] = []): void {
    this.tweens = [];
    this.token.visible = false;
    this.clearBeams();
    for (const desk of this.desks) desk.scale.setScalar(1);
    this.showStacks(rest);
    for (const [buyer, seller] of trades) this.addBeam(buyer, seller, 0.55);
    this.requestRender();
  }

  /** Plays one step, then shows the state after it. One thing moves at a time. */
  play(step: Step, rest: Rest[], duration: number): void {
    this.snap(this.rest);
    const done = () => {
      this.showStacks(rest);
      this.token.visible = false;
      this.clearBeams();
    };
    if (step.kind === "order") {
      const side = step.side === "buy" ? 0 : 1;
      const from = onRing(step.seat, RING - 0.5).setY(0.75);
      const to = onRing(step.seat, STACK_AT, side === 0 ? -STACK_SIDE : STACK_SIDE).setY(0.4);
      (this.token.material as THREE.MeshLambertMaterial).color.setHex(
        side === 0 ? COLORS.buy : COLORS.sell,
      );
      this.token.visible = true;
      this.tween(duration, done, (t) => {
        const k = ease(t);
        this.token.position.lerpVectors(from, to, k);
        this.token.position.y += Math.sin(Math.PI * k) * TOKEN_LIFT;
        this.token.rotation.y = k * Math.PI;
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
      const pair = [this.desks[step.buyer], this.desks[step.seller]];
      this.tween(
        duration,
        () => {
          for (const desk of pair) desk.scale.setScalar(1);
          done();
        },
        (t) => {
          const pulse = Math.sin(Math.PI * Math.min(1, t * 1.6));
          (beam.material as THREE.MeshBasicMaterial).opacity = 1 - t * t;
          for (const desk of pair) desk.scale.setScalar(1 + 0.12 * pulse);
        },
      );
    } else {
      // A post or a refused action moves nothing on the floor.
      const desk = this.desks[step.seat];
      this.tween(
        Math.min(duration, 500),
        () => {
          desk.scale.setScalar(1);
          done();
        },
        (t) => desk.scale.setScalar(1 + 0.1 * Math.sin(Math.PI * t)),
      );
    }
  }

  private tween(duration: number, finish: () => void, update: (t: number) => void): void {
    this.tweens.push({ start: performance.now(), duration, update, finish });
    this.requestRender();
  }

  private requestRender(): void {
    if (this.frame) return;
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      const running: Tween[] = [];
      for (const tween of this.tweens) {
        const t = Math.min(1, (now - tween.start) / tween.duration);
        tween.update(t);
        if (t < 1) running.push(tween);
        else tween.finish();
      }
      this.tweens = running;
      this.renderer.render(this.scene, this.camera);
      if (this.tweens.length) this.requestRender();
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
    this.camera.top = halfHeight + CAMERA_LIFT;
    this.camera.bottom = -halfHeight + CAMERA_LIFT;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
    this.renderer.render(this.scene, this.camera);
  }

  /** Where each desk's label goes, in CSS pixels from the canvas's corner. */
  deskPoints(): { x: number; y: number }[] {
    return this.desks.map((_, seat) => {
      const point = onRing(seat, RING + 0.75).setY(1.95).project(this.camera);
      return {
        x: ((point.x + 1) / 2) * this.size.width,
        y: ((1 - point.y) / 2) * this.size.height,
      };
    });
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    this.tweens = [];
    this.scene.traverse((object) => {
      if (object instanceof THREE.Mesh) {
        object.geometry.dispose();
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        for (const material of materials) material.dispose();
      }
    });
    this.boardTexture.dispose();
    this.renderer.dispose();
  }
}
