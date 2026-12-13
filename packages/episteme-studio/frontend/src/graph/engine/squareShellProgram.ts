/**
 * 4-Layer Concentric Node Shaders for Sigma.js v3:
 * - Circle (`shell`): `@sigma/node-border` `createNodeBorderProgram`
 * - Square (`square`): Custom GLSL Chebyshev `SquareShellProgram` with 0.9 area correction
 */

import { createNodeBorderProgram } from "@sigma/node-border";
import { NodeProgram, type ProgramInfo } from "sigma/rendering";
import type { NodeDisplayData, RenderParams } from "sigma/types";
import { floatColor } from "sigma/utils";
import { drawHoverCard, drawNodeLabel } from "./graphVisuals.ts";

type Attributes = Record<string, any>;

export interface FourLayerNodeDisplayData extends NodeDisplayData {
  ringColor?: string;
  borderColor?: string;
  shellColor?: string;
}

const UNIFORMS = ["u_sizeRatio", "u_correctionRatio", "u_matrix"] as const;

const VERTEX_SHADER_SOURCE = /* glsl */ `
attribute vec2 a_position;
attribute float a_size;
attribute float a_angle;
attribute vec4 a_id;
attribute vec4 a_color;
attribute vec4 a_shellColor;
attribute vec4 a_borderColor;
attribute vec4 a_ringColor;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;

varying vec2 v_diffVector;
varying float v_radius;
varying vec4 v_color;
varying vec4 v_shellColor;
varying vec4 v_borderColor;
varying vec4 v_ringColor;

void main() {
  float size = a_size * u_correctionRatio / u_sizeRatio * 2.8284271247461903 * 0.9;
  vec2 diffVector = size * vec2(cos(a_angle), sin(a_angle));
  vec2 position = a_position + diffVector;
  gl_Position = vec4((u_matrix * vec3(position, 1.0)).xy, 0.0, 1.0);

  v_radius = size / 1.4142135623730951;
  v_diffVector = diffVector;

  #ifdef PICKING_MODE
  v_color = a_id;
  #else
  v_color = a_color;
  v_shellColor = a_shellColor;
  v_borderColor = a_borderColor;
  v_ringColor = a_ringColor;
  #endif
}
`;

const FRAGMENT_SHADER_SOURCE = /* glsl */ `
precision highp float;

varying vec2 v_diffVector;
varying float v_radius;
varying vec4 v_color;
varying vec4 v_shellColor;
varying vec4 v_borderColor;
varying vec4 v_ringColor;

uniform float u_correctionRatio;

const float bias = 255.0 / 254.0;
const vec4 transparent = vec4(0.0, 0.0, 0.0, 0.0);

void main(void) {
  float dist = max(abs(v_diffVector.x), abs(v_diffVector.y));

  #ifdef PICKING_MODE
  if (dist > v_radius) {
    gl_FragColor = transparent;
  } else {
    gl_FragColor = v_color;
    gl_FragColor.a *= bias;
  }
  #else
  float aaBorder = 2.0 * u_correctionRatio;

  float r0 = v_radius;
  float r1 = r0 - v_radius * 0.10;
  float r2 = r1 - v_radius * 0.07;
  float r3 = r2 - v_radius * 0.30;

  vec4 c0 = transparent;
  vec4 c1 = v_ringColor;
  c1.a *= bias;
  vec4 c2 = v_borderColor;
  c2.a *= bias;
  vec4 c3 = v_shellColor;
  c3.a *= bias;
  vec4 c4 = v_color;
  c4.a *= bias;

  if (dist > r0) {
    gl_FragColor = c0;
  } else if (dist > r0 - aaBorder) {
    gl_FragColor = mix(c1, c0, (dist - (r0 - aaBorder)) / aaBorder);
  } else if (dist > r1) {
    gl_FragColor = c1;
  } else if (dist > r1 - aaBorder) {
    gl_FragColor = mix(c2, c1, (dist - (r1 - aaBorder)) / aaBorder);
  } else if (dist > r2) {
    gl_FragColor = c2;
  } else if (dist > r2 - aaBorder) {
    gl_FragColor = mix(c3, c2, (dist - (r2 - aaBorder)) / aaBorder);
  } else if (dist > r3) {
    gl_FragColor = c3;
  } else if (dist > r3 - aaBorder) {
    gl_FragColor = mix(c4, c3, (dist - (r3 - aaBorder)) / aaBorder);
  } else {
    gl_FragColor = c4;
  }
  #endif
}
`;

export class SquareShellProgram<
  N extends Attributes = Attributes,
  E extends Attributes = Attributes,
  G extends Attributes = Attributes,
> extends NodeProgram<(typeof UNIFORMS)[number], N, E, G> {
  drawLabel = drawNodeLabel as never;
  drawHover = drawHoverCard as never;

  getDefinition() {
    return {
      VERTICES: 6,
      VERTEX_SHADER_SOURCE,
      FRAGMENT_SHADER_SOURCE,
      METHOD: WebGLRenderingContext.TRIANGLES,
      UNIFORMS,
      ATTRIBUTES: [
        { name: "a_position", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_id", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_size", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_color", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_shellColor", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_borderColor", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_ringColor", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
      ],
      CONSTANT_ATTRIBUTES: [{ name: "a_angle", size: 1, type: WebGLRenderingContext.FLOAT }],
      CONSTANT_DATA: [
        [-Math.PI / 4],
        [Math.PI / 4],
        [(Math.PI * 3) / 4],
        [-Math.PI / 4],
        [(Math.PI * 3) / 4],
        [(-Math.PI * 3) / 4],
      ],
    };
  }

  processVisibleItem(nodeIndex: number, startIndex: number, data: FourLayerNodeDisplayData): void {
    const array = this.array;
    array[startIndex++] = data.x;
    array[startIndex++] = data.y;
    array[startIndex++] = nodeIndex;
    array[startIndex++] = data.size;
    array[startIndex++] = floatColor(data.color);
    array[startIndex++] = floatColor(data.shellColor || data.color);
    array[startIndex++] = floatColor(data.borderColor || "rgba(0,0,0,0)");
    array[startIndex++] = floatColor(data.ringColor || "rgba(0,0,0,0)");
  }

  setUniforms(params: RenderParams, { gl, uniformLocations }: ProgramInfo): void {
    const { u_sizeRatio, u_correctionRatio, u_matrix } = uniformLocations;
    gl.uniform1f(u_sizeRatio, params.sizeRatio);
    gl.uniform1f(u_correctionRatio, params.correctionRatio);
    gl.uniformMatrix3fv(u_matrix, false, params.matrix);
  }
}

export function createCircleShellProgram() {
  return createNodeBorderProgram({
    borders: [
      { size: { value: 0.1 }, color: { attribute: "ringColor" } },
      { size: { value: 0.07 }, color: { attribute: "borderColor" } },
      { size: { value: 0.3 }, color: { attribute: "shellColor" } },
      { size: { fill: true }, color: { attribute: "color" } },
    ],
    drawLabel: drawNodeLabel as never,
    drawHover: drawHoverCard as never,
  });
}
