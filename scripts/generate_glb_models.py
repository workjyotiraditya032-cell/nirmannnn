"""Generate spec-compliant glTF 2.0 binary (.glb) 3D infrastructure models for CesiumJS."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

Vec3 = tuple[float, float, float]
RGBA = tuple[float, float, float, float]


class MeshBuilder:
    """Collects multi-part 3D primitives into glTF 2.0 primitives per material."""

    def __init__(self) -> None:
        self.materials: list[dict[str, object]] = []
        self.parts: list[tuple[list[Vec3], list[Vec3], list[int], int]] = []

    def add_material(
        self,
        name: str,
        color: RGBA,
        metallic: float = 0.2,
        roughness: float = 0.65,
        emissive: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> int:
        mat: dict[str, object] = {
            "name": name,
            "pbrMetallicRoughness": {
                "baseColorFactor": list(color),
                "metallicFactor": metallic,
                "roughnessFactor": roughness,
            },
        }
        if any(c > 0.0 for c in emissive):
            mat["emissiveFactor"] = list(emissive)
        self.materials.append(mat)
        return len(self.materials) - 1

    def add_box(
        self,
        cx: float,
        cy: float,
        cz: float,
        sx: float,
        sy: float,
        sz: float,
        material_idx: int,
    ) -> None:
        hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
        faces: list[tuple[Vec3, list[Vec3]]] = [
            ((0.0, 0.0, 1.0), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
            ((0.0, 0.0, -1.0), [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)]),
            ((1.0, 0.0, 0.0), [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)]),
            ((-1.0, 0.0, 0.0), [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)]),
            ((0.0, 1.0, 0.0), [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)]),
            ((0.0, -1.0, 0.0), [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)]),
        ]
        positions: list[Vec3] = []
        normals: list[Vec3] = []
        indices: list[int] = []
        for normal, quad in faces:
            base = len(positions)
            for vx, vy, vz in quad:
                positions.append((cx + vx, cy + vy, cz + vz))
                normals.append(normal)
            indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])
        self.parts.append((positions, normals, indices, material_idx))

    def add_cylinder(
        self,
        cx: float,
        cy: float,
        cz: float,
        r_bottom: float,
        r_top: float,
        height: float,
        segments: int,
        material_idx: int,
    ) -> None:
        hy = height / 2.0
        positions: list[Vec3] = []
        normals: list[Vec3] = []
        indices: list[int] = []

        for i in range(segments):
            a0 = 2.0 * math.pi * i / segments
            a1 = 2.0 * math.pi * (i + 1) / segments
            c0, s0 = math.cos(a0), math.sin(a0)
            c1, s1 = math.cos(a1), math.sin(a1)
            cm, sm = math.cos((a0 + a1) / 2.0), math.sin((a0 + a1) / 2.0)

            base = len(positions)
            positions.extend(
                [
                    (cx + r_bottom * c0, cy - hy, cz + r_bottom * s0),
                    (cx + r_bottom * c1, cy - hy, cz + r_bottom * s1),
                    (cx + r_top * c1, cy + hy, cz + r_top * s1),
                    (cx + r_top * c0, cy + hy, cz + r_top * s0),
                ]
            )
            normals.extend([(cm, 0.0, sm)] * 4)
            indices.extend([base, base + 2, base + 1, base, base + 3, base + 2])

        # Top cap
        if r_top > 0.001:
            top_center = len(positions)
            positions.append((cx, cy + hy, cz))
            normals.append((0.0, 1.0, 0.0))
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                positions.append((cx + r_top * math.cos(a), cy + hy, cz + r_top * math.sin(a)))
                normals.append((0.0, 1.0, 0.0))
            for i in range(segments):
                nxt = (i + 1) % segments
                indices.extend([top_center, top_center + 1 + nxt, top_center + 1 + i])

        # Bottom cap
        if r_bottom > 0.001:
            bot_center = len(positions)
            positions.append((cx, cy - hy, cz))
            normals.append((0.0, -1.0, 0.0))
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                positions.append(
                    (cx + r_bottom * math.cos(a), cy - hy, cz + r_bottom * math.sin(a))
                )
                normals.append((0.0, -1.0, 0.0))
            for i in range(segments):
                nxt = (i + 1) % segments
                indices.extend([bot_center, bot_center + 1 + i, bot_center + 1 + nxt])

        self.parts.append((positions, normals, indices, material_idx))

    def to_glb_bytes(self) -> bytes:
        bin_chunk = bytearray()
        buffer_views: list[dict[str, object]] = []
        accessors: list[dict[str, object]] = []
        primitives: list[dict[str, object]] = []

        for positions, normals, indices, mat_idx in self.parts:
            pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
            norm_bytes = b"".join(struct.pack("<3f", *n) for n in normals)
            idx_bytes = b"".join(struct.pack("<H", idx) for idx in indices)

            while len(idx_bytes) % 4 != 0:
                idx_bytes += b"\x00\x00"

            pos_offset = len(bin_chunk)
            bin_chunk.extend(pos_bytes)
            norm_offset = len(bin_chunk)
            bin_chunk.extend(norm_bytes)
            idx_offset = len(bin_chunk)
            bin_chunk.extend(idx_bytes)

            xs = [p[0] for p in positions]
            ys = [p[1] for p in positions]
            zs = [p[2] for p in positions]

            bv_pos = len(buffer_views)
            buffer_views.append(
                {
                    "buffer": 0,
                    "byteOffset": pos_offset,
                    "byteLength": len(pos_bytes),
                    "target": 34962,
                }
            )
            bv_norm = len(buffer_views)
            buffer_views.append(
                {
                    "buffer": 0,
                    "byteOffset": norm_offset,
                    "byteLength": len(norm_bytes),
                    "target": 34962,
                }
            )
            bv_idx = len(buffer_views)
            buffer_views.append(
                {
                    "buffer": 0,
                    "byteOffset": idx_offset,
                    "byteLength": len(indices) * 2,
                    "target": 34963,
                }
            )

            acc_pos = len(accessors)
            accessors.append(
                {
                    "bufferView": bv_pos,
                    "componentType": 5126,
                    "count": len(positions),
                    "type": "VEC3",
                    "min": [min(xs), min(ys), min(zs)],
                    "max": [max(xs), max(ys), max(zs)],
                }
            )
            acc_norm = len(accessors)
            accessors.append(
                {
                    "bufferView": bv_norm,
                    "componentType": 5126,
                    "count": len(normals),
                    "type": "VEC3",
                }
            )
            acc_idx = len(accessors)
            accessors.append(
                {
                    "bufferView": bv_idx,
                    "componentType": 5123,
                    "count": len(indices),
                    "type": "SCALAR",
                }
            )

            primitives.append(
                {
                    "attributes": {"POSITION": acc_pos, "NORMAL": acc_norm},
                    "indices": acc_idx,
                    "material": mat_idx,
                }
            )

        while len(bin_chunk) % 4 != 0:
            bin_chunk.append(0)

        gltf = {
            "asset": {"version": "2.0", "generator": "AFTERSHOCK GLB Builder"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": primitives}],
            "materials": self.materials,
            "buffers": [{"byteLength": len(bin_chunk)}],
            "bufferViews": buffer_views,
            "accessors": accessors,
        }

        json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
        while len(json_bytes) % 4 != 0:
            json_bytes += b" "

        total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
        header = struct.pack("<3I", 0x46546C67, 2, total_len)
        json_hdr = struct.pack("<2I", len(json_bytes), 0x4E4F534A)
        bin_hdr = struct.pack("<2I", len(bin_chunk), 0x004E4942)
        return header + json_hdr + json_bytes + bin_hdr + bytes(bin_chunk)


def build_power_substation() -> bytes:
    m = MeshBuilder()
    concrete = m.add_material("concrete", (0.42, 0.45, 0.50, 1.0), 0.1, 0.9)
    steel = m.add_material("steel", (0.28, 0.34, 0.42, 1.0), 0.75, 0.4)
    copper = m.add_material("copper", (0.88, 0.65, 0.20, 1.0), 0.8, 0.3, (0.12, 0.08, 0.0))
    insulator = m.add_material("insulator", (0.78, 0.84, 0.92, 1.0), 0.2, 0.35)

    m.add_box(0, 0.4, 0, 10.0, 0.8, 8.0, concrete)
    m.add_box(-2.2, 2.2, 0, 2.8, 2.8, 2.4, steel)
    m.add_box(2.2, 2.2, 0, 2.8, 2.8, 2.4, steel)
    for x in (-2.6, -1.8, 1.8, 2.6):
        m.add_cylinder(x, 4.4, 0.0, 0.22, 0.16, 1.8, 10, insulator)
    # Overhead gantry
    m.add_box(-4.2, 3.6, -3.0, 0.35, 6.4, 0.35, copper)
    m.add_box(4.2, 3.6, -3.0, 0.35, 6.4, 0.35, copper)
    m.add_box(0.0, 6.7, -3.0, 9.0, 0.35, 0.35, copper)
    return m.to_glb_bytes()


def build_water_pump() -> bytes:
    m = MeshBuilder()
    concrete = m.add_material("concrete", (0.45, 0.48, 0.54, 1.0), 0.1, 0.85)
    tank = m.add_material("water_tank", (0.22, 0.58, 0.85, 1.0), 0.45, 0.4)
    pump_house = m.add_material("pump_house", (0.68, 0.74, 0.82, 1.0), 0.3, 0.55)
    pipe = m.add_material("pipe", (0.30, 0.38, 0.45, 1.0), 0.8, 0.35)

    m.add_box(0, 0.35, 0, 9.5, 0.7, 7.5, concrete)
    m.add_box(-2.0, 2.1, 0.5, 4.2, 2.8, 3.6, pump_house)
    m.add_cylinder(2.2, 2.6, -1.2, 1.5, 1.5, 3.8, 16, tank)
    m.add_cylinder(2.2, 2.3, 1.8, 1.2, 1.2, 3.2, 16, tank)
    m.add_box(0.2, 1.2, 0.5, 3.5, 0.5, 0.5, pipe)
    return m.to_glb_bytes()


def build_hospital() -> bytes:
    m = MeshBuilder()
    facade = m.add_material("facade", (0.88, 0.91, 0.95, 1.0), 0.1, 0.55)
    wing = m.add_material("wing", (0.72, 0.78, 0.86, 1.0), 0.15, 0.6)
    cross_red = m.add_material("cross", (0.90, 0.18, 0.22, 1.0), 0.1, 0.4, (0.2, 0.02, 0.02))
    helipad = m.add_material("helipad", (0.20, 0.24, 0.30, 1.0), 0.2, 0.8)

    m.add_box(0, 2.0, 0, 12.0, 4.0, 7.5, wing)
    m.add_box(-1.5, 5.2, 0, 6.5, 4.8, 5.2, facade)
    # Helipad on roof
    m.add_cylinder(-1.5, 7.7, 0, 2.1, 2.1, 0.25, 18, helipad)
    # Medical cross emblem
    m.add_box(-1.5, 7.88, 0, 1.6, 0.1, 0.42, cross_red)
    m.add_box(-1.5, 7.88, 0, 0.42, 0.1, 1.6, cross_red)
    m.add_box(3.8, 3.6, 2.6, 2.2, 0.4, 2.0, cross_red)
    return m.to_glb_bytes()


def build_telecom_tower() -> bytes:
    m = MeshBuilder()
    shelter = m.add_material("shelter", (0.55, 0.60, 0.66, 1.0), 0.3, 0.6)
    lattice = m.add_material("lattice", (0.78, 0.82, 0.88, 1.0), 0.8, 0.3)
    antenna = m.add_material("antenna", (0.70, 0.48, 0.95, 1.0), 0.3, 0.4, (0.15, 0.05, 0.25))

    m.add_box(0, 0.8, 2.2, 3.6, 1.6, 2.8, shelter)
    m.add_cylinder(0, 7.0, 0, 1.3, 0.35, 14.0, 6, lattice)
    for angle_deg in (0, 120, 240):
        rad = math.radians(angle_deg)
        ax = 0.85 * math.cos(rad)
        az = 0.85 * math.sin(rad)
        m.add_box(ax, 12.5, az, 0.4, 2.0, 0.6, antenna)
    m.add_cylinder(0, 14.6, 0, 0.3, 0.05, 1.4, 8, antenna)
    return m.to_glb_bytes()


def build_road_segment() -> bytes:
    m = MeshBuilder()
    asphalt = m.add_material("asphalt", (0.22, 0.25, 0.30, 1.0), 0.05, 0.9)
    pier = m.add_material("pier", (0.52, 0.55, 0.60, 1.0), 0.1, 0.85)
    stripe = m.add_material("stripe", (0.95, 0.80, 0.25, 1.0), 0.1, 0.6)

    m.add_box(0, 1.8, 0, 12.0, 0.65, 4.6, asphalt)
    m.add_box(-4.0, 0.75, 0, 1.2, 1.5, 3.6, pier)
    m.add_box(4.0, 0.75, 0, 1.2, 1.5, 3.6, pier)
    m.add_box(0, 2.16, 2.1, 12.0, 0.35, 0.22, pier)
    m.add_box(0, 2.16, -2.1, 12.0, 0.35, 0.22, pier)
    for x in (-4.0, 0.0, 4.0):
        m.add_box(x, 2.16, 0.0, 2.0, 0.06, 0.2, stripe)
    return m.to_glb_bytes()


def build_coordination_node() -> bytes:
    m = MeshBuilder()
    bunker = m.add_material("bunker", (0.30, 0.38, 0.48, 1.0), 0.4, 0.55)
    radome = m.add_material("radome", (0.20, 0.82, 0.90, 1.0), 0.2, 0.3, (0.05, 0.2, 0.25))

    m.add_cylinder(0, 2.0, 0, 4.4, 3.8, 4.0, 8, bunker)
    m.add_cylinder(0, 5.1, 0, 1.6, 1.1, 2.2, 12, radome)
    m.add_box(3.2, 1.2, 0, 2.2, 2.4, 2.4, bunker)
    return m.to_glb_bytes()


def build_demand_node() -> bytes:
    m = MeshBuilder()
    body = m.add_material("building", (0.48, 0.55, 0.65, 1.0), 0.15, 0.65)
    roof = m.add_material("roof", (0.32, 0.37, 0.44, 1.0), 0.25, 0.7)

    m.add_box(0, 2.2, 0, 4.8, 4.4, 4.8, body)
    m.add_box(0, 4.8, 0, 2.4, 1.0, 2.4, roof)
    return m.to_glb_bytes()


def main() -> None:
    out_dir = Path(__file__).resolve().parents[1] / "apps" / "web" / "public" / "models"
    out_dir.mkdir(parents=True, exist_ok=True)
    builders = {
        "power_substation.glb": build_power_substation,
        "water_pump.glb": build_water_pump,
        "hospital.glb": build_hospital,
        "telecom_tower.glb": build_telecom_tower,
        "road_segment.glb": build_road_segment,
        "coordination_node.glb": build_coordination_node,
        "demand_node.glb": build_demand_node,
    }
    for filename, fn in builders.items():
        data = fn()
        (out_dir / filename).write_bytes(data)
        print(f"Generated {filename} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
