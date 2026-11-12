/*
constants/types.ts
与 Element Plus 对齐的展示类型。

单独放一个文件是为了让 `constants/status.ts` 不直接依赖 element-plus 的类型，
单测里 import status.ts 时不必把整个组件库拖进来。
*/
export type TagType = 'primary' | 'success' | 'warning' | 'danger' | 'info'
