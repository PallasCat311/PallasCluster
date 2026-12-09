"""Partition OpenSCAD's evaluated CSG, keeping operand order for subtraction."""
from dataclasses import dataclass
import re

class Unsplittable(ValueError):
    pass

@dataclass
class Node:
    head: str
    children: list

    @property
    def op(self):
        return self.head.partition('(')[0].strip()

    def code(self):
        if not self.children:
            return self.head+';\n'
        return self.head+' {\n'+''.join(n.code() for n in self.children)+'}\n'

    def weight(self):
        # Relative tessellation and boolean work, not a time prediction.
        if self.children:
            total=sum(n.weight() for n in self.children)
            return total*(2 if self.op in ('difference','intersection','minkowski') else 1)
        match=re.search(r'\$fn\s*=\s*([\d.]+)',self.head)
        fn=min(10000,float(match[1]) or 24) if match else 24
        if self.op=='sphere':
            return max(1,fn*fn/12)
        if self.op in ('cylinder','circle'):
            return max(1,fn/3)
        return max(1,len(self.head)/100)

def parse(text):
    """Read only evaluated module calls. Braces inside quoted parameters are data."""
    root=Node('union()',[])
    stack=[root]
    start=0
    for m in re.finditer(r'"(?:\\.|[^"\\])*"|[{};"]',text):
        token=m[0]
        if token.startswith('"') and len(token)>1:
            continue
        head=text[start:m.start()].strip()
        start=m.end()
        if token=='}':
            if head or len(stack)==1:
                raise Unsplittable('Неверная структура CSG')
            stack.pop()
            continue
        if head.startswith(('!','%','*')) or token=='"':
            raise Unsplittable('Уберите модификаторы показа !, % и * для совместного режима.')
        head=head.lstrip('#').strip()
        if not re.fullmatch(r'[A-Za-z_]\w*\s*\(.*\)',head,re.S):
            raise Unsplittable('Не удалось разобрать узел CSG. Используйте полный рендер.')
        if head.startswith(('import(', 'surface(')):
            head=re.sub(r',\s*timestamp\s*=\s*-?\d+(?=\s*\))','',head)
        node=Node(head,[])
        stack[-1].children.append(node)
        if token=='{':
            stack.append(node)
    if len(stack)!=1 or text[start:].strip():
        raise Unsplittable('Неполное дерево CSG')
    return root

UNIONS={'union','group'}
WRAPPERS={'multmatrix','color','render'}
OPS={'union','difference','intersection','hull'}

def flatten_union(node):
    if node.op in UNIONS:
        for child in node.children:
            yield from flatten_union(child)
    elif node.op in WRAPPERS and node.children:
        for child in node.children:
            for leaf in flatten_union(child):
                yield Node(node.head,[leaf])
    else:
        yield node

@dataclass
class Plan:
    op: str
    pc: str
    phone: str
    phone_first: bool
    pc_count: int
    phone_count: int
    fraction: float

def split(text,share=50):
    if not 1<=share<=99:
        raise ValueError('Доля телефона должна быть от 1 до 99%')
    node=parse(text)
    wrappers=[]
    while True:
        if node.op in WRAPPERS and node.children:
            wrappers.append(node.head)
            node=Node('union()',node.children)
        elif node.op in UNIONS and len(node.children)==1:
            node=node.children[0]
        else:
            break
    op='union' if node.op in UNIONS else node.op
    parts=node.children
    if op in ('union','hull'):
        parts=[x for n in parts for x in flatten_union(n)]
    elif op=='difference' and parts:
        # Keep the positive body intact. Cuts may be united in any order.
        parts=[parts[0]]+[x for n in parts[1:] for x in flatten_union(n)]
    if op not in OPS or len(parts)<2:
        raise Unsplittable('Нет двух независимых 3D-ветвей. Выберите «Только смартфон» или «Только ноутбук».')
    weights=[n.weight() for n in parts]
    total=sum(weights)
    target=total*share/100
    order=sorted(range(len(parts)),key=lambda i:-weights[i])
    # Try both placements of the largest branch, then greedily fill the target.
    def candidate(first):
        picked={order[0]} if first else set()
        amount=weights[order[0]] if first else 0
        for i in order[1:]:
            if abs(amount+weights[i]-target)<abs(amount-target):
                picked.add(i)
                amount+=weights[i]
        if not picked:
            picked.add(order[-1])
        if len(picked)==len(parts):
            picked.remove(order[-1])
        return picked
    def score(picked):
        amount=sum(weights[i] for i in picked)
        return (abs(amount-target),amount,0 in picked)
    phone=min((candidate(False),candidate(True)),key=score)
    def branch(remote):
        nodes=[n for i,n in enumerate(parts) if (i in phone)==remote]
        operation='union' if op=='difference' and ((0 in phone)!=remote) else op
        sub=nodes[0] if len(nodes)==1 else Node(operation+'()',nodes)
        for head in reversed(wrappers):
            sub=Node(head,[sub])
        return sub.code()
    return Plan(op,branch(False),branch(True),0 in phone,len(parts)-len(phone),
                len(phone),sum(weights[i] for i in phone)/total)
