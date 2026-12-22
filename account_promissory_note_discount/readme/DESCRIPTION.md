Manage the promissory notes received from customers, from their reception to
their maturity:

- **Portfolio**: a customer payment registered in a promissory notes journal
  creates the note, with its number and due date.
- **Discount**: a remittance sends one or several notes to a bank and books the
  net amount received, the interest, the commission and the debt with the bank.
- **Maturity**: a daily scheduled action cancels the debt with the bank once the
  due date and some configurable grace days have passed.
- **Collection without discount**, by hand or by reconciling the bank statement.
- **Unpaid notes**, whether in portfolio, discounted or already considered
  collected, with their return fees and an optional invoice for the customer.
- **Outstanding risk by bank**, by customer and by due date.

The status of a note is deduced from its journal entries, so it stays right when
an entry is undone or reconciled from the bank statement.

It only depends on *Invoicing*. The accounts are configurable; those of the
Spanish chart of accounts are proposed when it is installed.
