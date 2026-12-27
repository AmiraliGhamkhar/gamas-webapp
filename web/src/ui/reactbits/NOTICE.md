# React Bits components in Gamas

`DotGrid` and `FadeContent` are copied from the React Bits source
(https://github.com/DavidHDev/react-bits, commit recorded in
`.agents/skills/react-bits/SOURCE.md`). They are used under the React Bits
license (MIT + Commons Clause, see `LICENSE-react-bits.md`), which allows
use in this project but not resale of the components as a product.

Local changes: the `'use client'` directive was removed (Vite bundles the
file as a client module), and `.d.ts` typings were added. Gamas-specific
colour and feature checks live in the `.tsx` wrappers, not in these files.
