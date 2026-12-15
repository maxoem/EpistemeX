/**
 * Custom GLSL Dashed-Edge Shaders for Sigma.js v3:
 * - `DashedEdgeProgram`: straight dashed edges (unmapped predicates, lost/polarity_inverted diffs, attack/undercut)
 * - `DashedEdgeCurveProgram`: curved dashed edges for parallel/reciprocal multigraph edges
 */

import { EdgeProgram, type ProgramInfo } from "sigma/rendering";
import type { EdgeDisplayData, NodeDisplayData, RenderParams } from "sigma/types";
import { floatColor } from "sigma/utils";

type Attributes = Record<string, any>;

export interface DashedEdgeDisplayData extends EdgeDisplayData {
  dashLength?: number;
  dashGap?: number;
  curvature?: number;
}

const STRAIGHT_UNIFORMS = [
  "u_matrix",
  "u_sizeRatio",
  "u_pixelRatio",
  "u_dimensions",
  "u_minEdgeThickness",
  "u_feather",
] as const;

const STRAIGHT_VERTEX_SHADER = /* glsl */ `
attribute vec4 a_id;
attribute vec4 a_color;
attribute vec2 a_positionStart;
attribute vec2 a_positionEnd;
attribute vec2 a_normal;
attribute float a_thickness;
attribute float a_dashLength;
attribute float a_dashGap;
attribute float a_positionCoef;
attribute float a_normalCoef;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_pixelRatio;
uniform vec2 u_dimensions;
uniform float u_minEdgeThickness;
uniform float u_feather;

varying vec4 v_color;
varying float v_along;
varying float v_crossDist;
varying float v_dashLength;
varying float v_dashGap;
varying float v_feather;
varying float v_halfThickness;

const float bias = 255.0 / 254.0;

void main() {
  float thickness = max(u_minEdgeThickness, a_thickness / u_sizeRatio) * u_pixelRatio;
  float halfThickness = thickness * 0.5;
  float feather = u_feather * u_pixelRatio;
  v_halfThickness = halfThickness;
  v_feather = feather;

  vec2 position = a_positionStart * (1.0 - a_positionCoef) + a_positionEnd * a_positionCoef;
  vec2 normal = a_normal * a_normalCoef;

  vec2 clipPos = (u_matrix * vec3(position, 1.0)).xy;
  vec2 clipNormal = (u_matrix * vec3(position + normal, 1.0)).xy - clipPos;
  vec2 pxNormal = clipNormal * u_dimensions * 0.5;
  float pxLen = length(pxNormal);
  vec2 unitPxNormal = pxLen > 0.0001 ? pxNormal / pxLen : vec2(0.0, 1.0);

  float outerHalf = halfThickness + feather;
  v_crossDist = a_normalCoef * outerHalf;

  vec2 offsetClip = (unitPxNormal * outerHalf) / (u_dimensions * 0.5);
  gl_Position = vec4(clipPos + offsetClip, 0.0, 1.0);

  vec2 delta = a_positionEnd - a_positionStart;
  vec2 clipDelta = (u_matrix * vec3(position + delta, 1.0)).xy - clipPos;
  float pxEdgeLen = length(clipDelta * u_dimensions * 0.5);
  v_along = a_positionCoef * pxEdgeLen;
  v_dashLength = a_dashLength * u_pixelRatio;
  v_dashGap = a_dashGap * u_pixelRatio;

  #ifdef PICKING_MODE
  v_color = a_id;
  #else
  v_color = a_color;
  #endif
  v_color.a *= bias;
}
`;

const STRAIGHT_FRAGMENT_SHADER = /* glsl */ `
precision highp float;

varying vec4 v_color;
varying float v_along;
varying float v_crossDist;
varying float v_dashLength;
varying float v_dashGap;
varying float v_feather;
varying float v_halfThickness;

const vec4 transparent = vec4(0.0, 0.0, 0.0, 0.0);

void main(void) {
  #ifdef PICKING_MODE
  gl_FragColor = v_color;
  #else
  float crossAlpha = 1.0 - smoothstep(max(0.0, v_halfThickness - v_feather), v_halfThickness + v_feather * 0.25, abs(v_crossDist));
  if (crossAlpha <= 0.01) {
    discard;
  }
  float period = max(2.0, v_dashLength + v_dashGap);
  float phase = mod(v_along, period);
  float dashAlpha = 1.0;
  if (phase > v_dashLength) {
    dashAlpha = 1.0 - smoothstep(v_dashLength, v_dashLength + 1.0, phase);
  } else if (phase < 1.0) {
    dashAlpha = smoothstep(0.0, 1.0, phase);
  }
  float alpha = dashAlpha * crossAlpha;
  if (alpha <= 0.01) {
    discard;
  }
  gl_FragColor = mix(transparent, v_color, alpha);
  #endif
}
`;

export class DashedEdgeProgram<
  N extends Attributes = Attributes,
  E extends Attributes = Attributes,
  G extends Attributes = Attributes,
> extends EdgeProgram<(typeof STRAIGHT_UNIFORMS)[number], N, E, G> {
  drawLabel = undefined;

  getDefinition() {
    return {
      VERTICES: 6,
      VERTEX_SHADER_SOURCE: STRAIGHT_VERTEX_SHADER,
      FRAGMENT_SHADER_SOURCE: STRAIGHT_FRAGMENT_SHADER,
      METHOD: WebGLRenderingContext.TRIANGLES,
      UNIFORMS: STRAIGHT_UNIFORMS,
      ATTRIBUTES: [
        { name: "a_positionStart", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_positionEnd", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_normal", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_thickness", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_dashLength", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_dashGap", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_color", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_id", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
      ],
      CONSTANT_ATTRIBUTES: [
        { name: "a_positionCoef", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_normalCoef", size: 1, type: WebGLRenderingContext.FLOAT },
      ],
      CONSTANT_DATA: [
        [0, 1],
        [0, -1],
        [1, 1],
        [1, 1],
        [0, -1],
        [1, -1],
      ],
    };
  }

  processVisibleItem(
    edgeIndex: number,
    startIndex: number,
    sourceData: NodeDisplayData,
    targetData: NodeDisplayData,
    data: DashedEdgeDisplayData,
  ): void {
    const thickness = data.size || 1;
    const x1 = sourceData.x;
    const y1 = sourceData.y;
    const x2 = targetData.x;
    const y2 = targetData.y;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const worldLen = Math.hypot(dx, dy) || 1;
    const nx = -dy / worldLen;
    const ny = dx / worldLen;

    const dashLength = data.dashLength ?? 6;
    const dashGap = data.dashGap ?? 4;
    const color = floatColor(data.color);

    const array = this.array;
    array[startIndex++] = x1;
    array[startIndex++] = y1;
    array[startIndex++] = x2;
    array[startIndex++] = y2;
    array[startIndex++] = nx;
    array[startIndex++] = ny;
    array[startIndex++] = thickness;
    array[startIndex++] = dashLength;
    array[startIndex++] = dashGap;
    array[startIndex++] = color;
    array[startIndex++] = edgeIndex;
  }

  setUniforms(params: RenderParams, { gl, uniformLocations }: ProgramInfo): void {
    const { u_matrix, u_sizeRatio, u_pixelRatio, u_dimensions, u_minEdgeThickness, u_feather } = uniformLocations;
    gl.uniformMatrix3fv(u_matrix, false, params.matrix);
    gl.uniform1f(u_sizeRatio, params.sizeRatio);
    gl.uniform1f(u_pixelRatio, params.pixelRatio);
    gl.uniform2f(u_dimensions, params.width * params.pixelRatio, params.height * params.pixelRatio);
    gl.uniform1f(u_minEdgeThickness, params.minEdgeThickness);
    gl.uniform1f(u_feather, params.antiAliasingFeather);
  }
}

const CURVE_UNIFORMS = [
  "u_matrix",
  "u_sizeRatio",
  "u_pixelRatio",
  "u_dimensions",
  "u_minEdgeThickness",
  "u_feather",
] as const;

const CURVE_VERTEX_SHADER = /* glsl */ `
attribute vec4 a_id;
attribute vec4 a_color;
attribute float a_direction;
attribute float a_thickness;
attribute vec2 a_source;
attribute vec2 a_target;
attribute float a_current;
attribute float a_curvature;
attribute float a_dashLength;
attribute float a_dashGap;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_pixelRatio;
uniform vec2 u_dimensions;
uniform float u_minEdgeThickness;
uniform float u_feather;

varying vec4 v_color;
varying float v_thickness;
varying float v_feather;
varying vec2 v_cpA;
varying vec2 v_cpB;
varying vec2 v_cpC;
varying float v_arcLen;
varying float v_dashLength;
varying float v_dashGap;

const float bias = 255.0 / 254.0;
const float epsilon = 0.7;

vec2 clipspaceToViewport(vec2 pos, vec2 dimensions) {
  return vec2((pos.x + 1.0) * dimensions.x / 2.0, (pos.y + 1.0) * dimensions.y / 2.0);
}

vec2 viewportToClipspace(vec2 pos, vec2 dimensions) {
  return vec2(pos.x / dimensions.x * 2.0 - 1.0, pos.y / dimensions.y * 2.0 - 1.0);
}

void main() {
  float minThickness = u_minEdgeThickness;
  vec2 position = a_source * max(0.0, a_current) + a_target * max(0.0, 1.0 - a_current);
  position = (u_matrix * vec3(position, 1.0)).xy;

  vec2 source = (u_matrix * vec3(a_source, 1.0)).xy;
  vec2 target = (u_matrix * vec3(a_target, 1.0)).xy;

  vec2 viewportPosition = clipspaceToViewport(position, u_dimensions);
  vec2 viewportSource = clipspaceToViewport(source, u_dimensions);
  vec2 viewportTarget = clipspaceToViewport(target, u_dimensions);

  vec2 delta = viewportTarget.xy - viewportSource.xy;
  float len = max(1.0, length(delta));
  vec2 normal = vec2(-delta.y, delta.x) * a_direction;
  vec2 unitNormal = normal / len;
  float boundingBoxThickness = len * a_curvature;

  float curveThickness = max(minThickness, a_thickness / u_sizeRatio);
  v_thickness = curveThickness * u_pixelRatio;
  v_feather = u_feather;

  v_cpA = viewportSource;
  v_cpB = 0.5 * (viewportSource + viewportTarget) + unitNormal * a_direction * boundingBoxThickness;
  v_cpC = viewportTarget;
  v_arcLen = len * (1.0 + abs(a_curvature) * 0.5);
  v_dashLength = a_dashLength * u_pixelRatio;
  v_dashGap = a_dashGap * u_pixelRatio;

  vec2 viewportOffsetPosition = (
    viewportPosition +
    unitNormal * (boundingBoxThickness / 2.0 + sign(boundingBoxThickness) * (v_thickness + epsilon * u_pixelRatio)) *
    max(0.0, a_direction)
  );

  gl_Position = vec4(viewportToClipspace(viewportOffsetPosition, u_dimensions), 0.0, 1.0);

  #ifdef PICKING_MODE
  v_color = a_id;
  #else
  v_color = a_color;
  #endif
  v_color.a *= bias;
}
`;

const CURVE_FRAGMENT_SHADER = /* glsl */ `
precision highp float;

varying vec4 v_color;
varying float v_thickness;
varying float v_feather;
varying vec2 v_cpA;
varying vec2 v_cpB;
varying vec2 v_cpC;
varying float v_arcLen;
varying float v_dashLength;
varying float v_dashGap;

float det(vec2 a, vec2 b) {
  return a.x * b.y - b.x * a.y;
}

vec3 getDistanceAndT(vec2 b0, vec2 b1, vec2 b2) {
  float a = det(b0, b2), b = 2.0 * det(b1, b0), d = 2.0 * det(b2, b1);
  float f = b * d - a * a;
  vec2 d21 = b2 - b1, d10 = b1 - b0, d20 = b2 - b0;
  vec2 gf = 2.0 * (b * d21 + d * d10 + a * d20);
  gf = vec2(gf.y, -gf.x);
  vec2 pp = -f * gf / max(1e-5, dot(gf, gf));
  vec2 d0p = b0 - pp;
  float ap = det(d0p, d20), bp = 2.0 * det(d10, d0p);
  float denom = 2.0 * a + b + d;
  float t = clamp(abs(denom) > 1e-5 ? (ap + bp) / denom : 0.5, 0.0, 1.0);
  vec2 pt = mix(mix(b0, b1, t), mix(b1, b2, t), t);
  return vec3(length(pt), t, 0.0);
}

const vec4 transparent = vec4(0.0, 0.0, 0.0, 0.0);

void main(void) {
  vec3 res = getDistanceAndT(v_cpA - gl_FragCoord.xy, v_cpB - gl_FragCoord.xy, v_cpC - gl_FragCoord.xy);
  float dist = res.x;
  float tCurve = res.y;
  float halfThickness = v_thickness / 2.0;

  if (dist < halfThickness) {
    #ifdef PICKING_MODE
    gl_FragColor = v_color;
    #else
    float along = tCurve * v_arcLen;
    float period = max(2.0, v_dashLength + v_dashGap);
    float phase = mod(along, period);
    if (phase > v_dashLength) {
      discard;
    }
    float t = smoothstep(halfThickness - v_feather, halfThickness, dist);
    gl_FragColor = mix(v_color, transparent, t);
    #endif
  } else {
    gl_FragColor = transparent;
  }
}
`;

export class DashedEdgeCurveProgram<
  N extends Attributes = Attributes,
  E extends Attributes = Attributes,
  G extends Attributes = Attributes,
> extends EdgeProgram<(typeof CURVE_UNIFORMS)[number], N, E, G> {
  drawLabel = undefined;

  getDefinition() {
    return {
      VERTICES: 6,
      VERTEX_SHADER_SOURCE: CURVE_VERTEX_SHADER,
      FRAGMENT_SHADER_SOURCE: CURVE_FRAGMENT_SHADER,
      METHOD: WebGLRenderingContext.TRIANGLES,
      UNIFORMS: CURVE_UNIFORMS,
      ATTRIBUTES: [
        { name: "a_id", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_color", size: 4, type: WebGLRenderingContext.UNSIGNED_BYTE, normalized: true },
        { name: "a_thickness", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_source", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_target", size: 2, type: WebGLRenderingContext.FLOAT },
        { name: "a_curvature", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_dashLength", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_dashGap", size: 1, type: WebGLRenderingContext.FLOAT },
      ],
      CONSTANT_ATTRIBUTES: [
        { name: "a_current", size: 1, type: WebGLRenderingContext.FLOAT },
        { name: "a_direction", size: 1, type: WebGLRenderingContext.FLOAT },
      ],
      CONSTANT_DATA: [
        [1, 1],
        [0, 1],
        [0, -1],
        [1, 1],
        [0, -1],
        [1, -1],
      ],
    };
  }

  processVisibleItem(
    edgeIndex: number,
    startIndex: number,
    sourceData: NodeDisplayData,
    targetData: NodeDisplayData,
    data: DashedEdgeDisplayData,
  ): void {
    const array = this.array;
    const curvature = data.curvature ?? 0.18;
    const dashLength = data.dashLength ?? 6;
    const dashGap = data.dashGap ?? 4;
    const color = floatColor(data.color);
    const thickness = data.size || 1;

    array[startIndex++] = edgeIndex;
    array[startIndex++] = color;
    array[startIndex++] = thickness;
    array[startIndex++] = sourceData.x;
    array[startIndex++] = sourceData.y;
    array[startIndex++] = targetData.x;
    array[startIndex++] = targetData.y;
    array[startIndex++] = curvature;
    array[startIndex++] = dashLength;
    array[startIndex++] = dashGap;
  }

  setUniforms(params: RenderParams, { gl, uniformLocations }: ProgramInfo): void {
    const { u_matrix, u_sizeRatio, u_pixelRatio, u_dimensions, u_minEdgeThickness, u_feather } = uniformLocations;
    gl.uniformMatrix3fv(u_matrix, false, params.matrix);
    gl.uniform1f(u_sizeRatio, params.sizeRatio);
    gl.uniform1f(u_pixelRatio, params.pixelRatio);
    gl.uniform2f(u_dimensions, params.width * params.pixelRatio, params.height * params.pixelRatio);
    gl.uniform1f(u_minEdgeThickness, params.minEdgeThickness);
    gl.uniform1f(u_feather, params.antiAliasingFeather);
  }
}
