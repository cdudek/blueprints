import { z } from "zod";

export const mode = process.env.MODE;
export const parse = z.string();
