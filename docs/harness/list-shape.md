# The shape of a list

The one rule for how a list is laid out in C#, TypeScript and Python, in
every repository on this harness. A target's style guide cites this file
rather than restating it. `.github/list-shape-gate/` holds a pull request to
it; its `README.md` says what the gate reads and how to run its fixer.

## The rule

**A list is on one line where that line fits the width, and otherwise each
of its elements has a line of its own.** One continuation line holding them
all is as ragged as three elements on one line and two on the next.

A list is anything separated by commas:

- the parameters of a method, a constructor, a record or a lambda, and the
  arguments of a call or an attribute;
- the elements of a collection, an array, a set, a dictionary or a tuple,
  and the subscripts of an index;
- the members of an initialiser, an object literal or an enum;
- type parameters and type arguments;
- the names of one import;
- several names in one declaration, which becomes one declaration for each
  name where it does not fit one line.

An element is one however much it holds: a lambda among the arguments is an
argument like the others, and gets its line. A list inside an element is
judged for itself, so an outer list in a column may hold inner ones on one
line each.

A list already in a column stays there though it would fit one line: that
break is the author's, for reading.

```csharp
// one line, or one line for each
Send(order, customer, cancellationToken);

Send(
    order,
    customer,
    item => item.Price * item.Count,
    cancellationToken);
```

## The width and the brackets

The width is 120 columns. TypeScript's is Prettier's to decide, with the
rest of its layout, so four shapes Prettier writes keep the rule: a list
whose first or last element alone runs over several lines, a test whose body
stands between its name and its time limit, an array of numbers filled to
the width, and a line Prettier leaves long.

Elements are indented one step from the line the list opens on: four
columns, two in TypeScript.

- **C#**: `(` and `<` end their line and `)` and `>` follow the last
  element, but for a tuple whose last element ends in a lambda's block: its
  `)` has its own line, since the C# formatter lets none follow that brace.
  The `{` of an initialiser and the `[` of a collection take lines of their
  own, and so do their closers.
- **TypeScript**: the opener ends its line and the closer has its own.
- **Python**: the opener ends its line. The closer follows the last element,
  or has its own line after a trailing comma, a comment or in the header of
  a block, whose body would otherwise run on from the last element.

## What is left alone

- **A table**: numbers or rows kept in columns, where the columns are what is
  read. A comment holding `list-shape: table` marks it, on the line the list
  opens on, on the line above or first inside the brackets, and covers every
  list within.

  ```python
  # list-shape: table
  WEIGHTS = [
      1, 0, 0,
      0, 1, 0,
  ]
  ```

- **What stands inside a string**, the holes of an interpolated one included.
- **Generated files**, by the target's own exclusions.
- **A list with a preprocessor directive between its elements.**
- **A type's bases and its constraints**, which no bracket holds.
