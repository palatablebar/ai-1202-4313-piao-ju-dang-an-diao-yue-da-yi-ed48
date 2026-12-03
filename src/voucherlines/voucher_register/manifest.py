from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class VoucherRegisterAttributes:
    class_: str
    purpose: tuple[str, ...]
    locator: str
    effective_at: int
    retired_at: int
    copy_issued: bool

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'class', 'purpose', 'locator', 'effective_at', 'retired_at', 'copy_issued'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'class' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'class')
        class_ = text(attributes['class'], 'class', 96)
        if 'purpose' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'purpose')
        purpose = words(attributes['purpose'], 'purpose')
        if 'locator' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'locator')
        locator = text(attributes['locator'], 'locator', 96)
        if 'effective_at' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'effective_at')
        effective_at = integer(attributes['effective_at'], 'effective_at')
        if 'retired_at' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'retired_at')
        retired_at = integer(attributes['retired_at'], 'retired_at')
        if 'copy_issued' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'copy_issued')
        if type(attributes['copy_issued']) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'copy_issued')
        copy_issued = attributes['copy_issued']
        return cls(
            class_=class_,
            purpose=purpose,
            locator=locator,
            effective_at=effective_at,
            retired_at=retired_at,
            copy_issued=copy_issued,
        )

    def export(self):
        return {
            'class': self.class_,
            'purpose': self.purpose,
            'locator': self.locator,
            'effective_at': self.effective_at,
            'retired_at': self.retired_at,
            'copy_issued': self.copy_issued,
        }


def custody_clause_window(fields):
    if fields['effective_at'] >= fields['retired_at'] or not fields['purpose']:
        raise Problem('CUSTODY_CLAUSE_INCOMPLETE')


def validate_fields(fields, schema):
    verified = VoucherRegisterAttributes.read(fields).export()
    custody_clause_window(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, changes in versions.items():
        revisions = defaultdict(list)
        for file_line, content in changes:
            revisions[content['revision']].append((file_line, content))
        latest_revision = max(revisions)
        for revision in sorted(revisions, reverse=True):
            entries = revisions[revision]
            contents = {fingerprint(body) for _,body in entries}
            if revision < latest_revision:
                discarded = entries
                reason = 'SUPERSEDED_INGEST_VERSION'
            elif len(contents) > 1:
                discarded = entries
                reason = 'HEAD_REQUIRES_RECONCILIATION'
            else:
                ordered.append(entries[0][1])
                discarded = entries[1:]
                reason = 'DUPLICATED_INGEST_VERSION'
            rejected.extend(dict(line=line,error=reason,key=identity) for line,_ in discarded)
    ordered.sort(key=lambda item: item['key'])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
