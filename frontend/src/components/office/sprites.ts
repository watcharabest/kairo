import type { Facing } from "@/components/office/types";
import type { AgentId } from "@/lib/types";

export const SPRITE_FRAME_SIZE = 24;
export const SPRITE_SHEET_COLS = 4;
export const SPRITE_SHEET_ROWS = 5;

export interface AgentSpriteMeta {
  id: AgentId;
  code: string;
  name: string;
  roleShort: string;
  sheetUrl: string;
  accent: string;
  skin: string;
  hair: string;
  outfit: string;
  outfitDark: string;
  trim: string;
  pants: string;
  shoes: string;
  accessory:
    | "antenna"
    | "cap"
    | "glasses"
    | "visor"
    | "eyepiece"
    | "mic"
    | "crown_trim"
    | "badge";
}

export const AGENT_SPRITE_META: Readonly<Record<AgentId, AgentSpriteMeta>> = {
  scout: {
    id: "scout",
    code: "01",
    name: "Scout",
    roleShort: "Scanner",
    sheetUrl: "/sprites/office/scout.png",
    accent: "#06B6D4",
    skin: "#F2C7A5",
    hair: "#3B2820",
    outfit: "#0891B2",
    outfitDark: "#0E7490",
    trim: "#67E8F9",
    pants: "#1E293B",
    shoes: "#0F172A",
    accessory: "antenna",
  },
  gatekeeper: {
    id: "gatekeeper",
    code: "02",
    name: "Gatekeeper",
    roleShort: "Macro Gate",
    sheetUrl: "/sprites/office/gatekeeper.png",
    accent: "#10B981",
    skin: "#E5B490",
    hair: "#27272A",
    outfit: "#047857",
    outfitDark: "#065F46",
    trim: "#D9BA7A",
    pants: "#1F2937",
    shoes: "#111827",
    accessory: "cap",
  },
  strategist: {
    id: "strategist",
    code: "03",
    name: "Strategist",
    roleShort: "R5 Ranker",
    sheetUrl: "/sprites/office/strategist.png",
    accent: "#3B82F6",
    skin: "#F5D0B5",
    hair: "#5C3A21",
    outfit: "#2563EB",
    outfitDark: "#1D4ED8",
    trim: "#BFDBFE",
    pants: "#1E293B",
    shoes: "#0F172A",
    accessory: "glasses",
  },
  gap_sentinel: {
    id: "gap_sentinel",
    code: "04",
    name: "Gap Sentinel",
    roleShort: "ATR Guard",
    sheetUrl: "/sprites/office/gap_sentinel.png",
    accent: "#F59E0B",
    skin: "#D99F78",
    hair: "#1F1612",
    outfit: "#D97706",
    outfitDark: "#B45309",
    trim: "#FDE68A",
    pants: "#292524",
    shoes: "#1C1917",
    accessory: "visor",
  },
  ml_oracle: {
    id: "ml_oracle",
    code: "05",
    name: "ML Oracle",
    roleShort: "Meta Model",
    sheetUrl: "/sprites/office/ml_oracle.png",
    accent: "#8B5CF6",
    skin: "#F0C3A2",
    hair: "#4C1D95",
    outfit: "#6D28D9",
    outfitDark: "#5B21B6",
    trim: "#22D3EE",
    pants: "#1F2937",
    shoes: "#0F172A",
    accessory: "eyepiece",
  },
  catalyst: {
    id: "catalyst",
    code: "06",
    name: "Catalyst",
    roleShort: "News/Alerts",
    sheetUrl: "/sprites/office/catalyst.png",
    accent: "#F43F5E",
    skin: "#EAC09F",
    hair: "#7C2D12",
    outfit: "#E11D48",
    outfitDark: "#BE123C",
    trim: "#FECDD3",
    pants: "#27272A",
    shoes: "#18181B",
    accessory: "mic",
  },
  investment_committee: {
    id: "investment_committee",
    code: "07",
    name: "Investment Committee",
    roleShort: "Bull/Bear",
    sheetUrl: "/sprites/office/investment_committee.png",
    accent: "#A855F7",
    skin: "#DDA580",
    hair: "#52525B",
    outfit: "#7E22CE",
    outfitDark: "#581C87",
    trim: "#FACC15",
    pants: "#18181B",
    shoes: "#09090B",
    accessory: "crown_trim",
  },
  risk_coach: {
    id: "risk_coach",
    code: "08",
    name: "Chief Risk & Coach",
    roleShort: "1-Slot Risk",
    sheetUrl: "/sprites/office/risk_coach.png",
    accent: "#14B8A6",
    skin: "#F1C8A8",
    hair: "#334155",
    outfit: "#0F766E",
    outfitDark: "#115E59",
    trim: "#EAB308",
    pants: "#1C1917",
    shoes: "#0C0A09",
    accessory: "badge",
  },
};

export interface SpriteSheetCache {
  images: Partial<Record<AgentId, HTMLImageElement>>;
  ready: Partial<Record<AgentId, boolean>>;
}

export function createSpriteSheetCache(onLoaded?: () => void): SpriteSheetCache {
  const cache: SpriteSheetCache = { images: {}, ready: {} };
  if (typeof window === "undefined") return cache;

  for (const meta of Object.values(AGENT_SPRITE_META)) {
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      cache.ready[meta.id] = true;
      onLoaded?.();
    };
    img.onerror = () => {
      cache.ready[meta.id] = false;
    };
    img.src = meta.sheetUrl;
    cache.images[meta.id] = img;
  }

  return cache;
}

/**
 * Selects (col, row) frame inside the 4x5 sprite sheet.
 * Row 0: down, Row 1: up, Row 2: left, Row 3: right, Row 4: actions
 *   (0: typing-0, 1: typing-1, 2: coffee-0, 3: coffee-1)
 */
export function selectSpriteFrame(
  facing: Facing,
  mode: "idle" | "walk" | "typing" | "coffee",
  animTime: number
): { col: number; row: number } {
  if (mode === "typing") {
    const frame = Math.floor(animTime * 4.5) % 2;
    return { col: frame, row: 4 };
  }
  if (mode === "coffee") {
    const frame = Math.floor(animTime * 1.4) % 4 === 2 ? 3 : 2;
    return { col: frame, row: 4 };
  }
  const row = facing === "down" ? 0 : facing === "up" ? 1 : facing === "left" ? 2 : 3;
  if (mode === "walk") {
    const col = Math.floor(animTime * 8) % 4;
    return { col, row };
  }
  return { col: 0, row };
}

/**
 * Crisp immediate fallback pixel-art renderer matching our PNG sprite sheet
 * geometry, ensuring frame 0 never flickers before PNG images finish decoding.
 */
export function drawFallbackAgentSprite(
  ctx: CanvasRenderingContext2D,
  meta: AgentSpriteMeta,
  dx: number,
  dy: number,
  drawSize: number,
  facing: Facing,
  mode: "idle" | "walk" | "typing" | "coffee",
  animTime: number
) {
  const s = drawSize / 24;
  const step = mode === "walk" ? Math.floor(animTime * 8) % 4 : 0;
  const bob = mode === "walk" && (step === 1 || step === 3) ? -1 * s : 0;
  const legOffset = step === 1 ? -1 * s : step === 3 ? 1 * s : 0;

  const px = (x: number, y: number, w: number, h: number, color: string) => {
    ctx.fillStyle = color;
    ctx.fillRect(
      Math.round(dx + x * s),
      Math.round(dy + bob + y * s),
      Math.max(1, Math.round(w * s)),
      Math.max(1, Math.round(h * s))
    );
  };

  // Dark outline silhouette
  px(7, 2, 10, 8, "#111318");
  px(6, 10, 12, 8, "#111318");
  px(7, 18, 4, 4, "#111318");
  px(13, 18, 4, 4, "#111318");

  // Hair / Head
  px(8, 3, 8, 6, meta.hair);
  if (facing !== "up") {
    px(8, 5, 8, 4, meta.skin);
    const eyeY = 6;
    if (facing === "left") {
      px(9, eyeY, 1, 2, "#111318");
    } else if (facing === "right") {
      px(14, eyeY, 1, 2, "#111318");
    } else {
      px(9, eyeY, 1, 2, "#111318");
      px(14, eyeY, 1, 2, "#111318");
    }
  }

  // Torso
  px(7, 10, 10, 7, meta.outfit);
  px(7, 15, 10, 2, meta.outfitDark);
  px(10, 10, 4, 2, meta.trim);

  // Arms
  const armRaise = mode === "typing" ? (Math.floor(animTime * 4.5) % 2 === 0 ? -1 : 0) : 0;
  px(5, 10 + armRaise, 2, 6, meta.outfitDark);
  px(17, 10 - armRaise, 2, 6, meta.outfitDark);

  // Coffee cup
  if (mode === "coffee") {
    px(17, 11, 4, 4, "#FAF7F0");
    px(18, 12, 2, 1, "#78350F");
  }

  // Legs + shoes
  px(8 + legOffset / s, 17, 3, 4, meta.pants);
  px(13 - legOffset / s, 17, 3, 4, meta.pants);
  px(8 + legOffset / s, 20, 3, 2, meta.shoes);
  px(13 - legOffset / s, 20, 3, 2, meta.shoes);

  // Accessory highlight
  px(10, 2, 4, 1, meta.trim);
}
