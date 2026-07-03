# text_correction.py

import re
import logging
from symspellpy import SymSpell, Verbosity
from .config import OOAD_VOCAB

logger = logging.getLogger(__name__)

# High frequency weight for domain-specific terms
DOMAIN_FREQUENCY = 1000


def preprocess_domain_vocab(keywords_list):
    """
    Prepare domain vocabulary for SymSpell boosting.
    Returns a set of normalized domain terms.
    """
    if not keywords_list:
        return set()
    
    domain_terms = set()
    for keyword in keywords_list:
        # Normalize: lowercase, strip whitespace
        normalized = keyword.strip().lower()
        if normalized and len(normalized) >= 2:
            domain_terms.add(normalized)
    
    logger.debug(f"Preprocessed {len(domain_terms)} domain vocabulary terms")
    return domain_terms


def correct_text(raw_text, domain_vocab=None, max_edit_distance=2):
    """
    Correct OCR errors using SymSpell with domain vocabulary boosting.
    
    Args:
        raw_text: str, raw OCR output text
        domain_vocab: list or set, domain-specific keywords to boost (e.g., teacher's expected keywords)
        max_edit_distance: int, maximum edit distance for corrections (default: 2)
    
    Returns:
        str, corrected text
    """
    if not raw_text or not raw_text.strip():
        return ""
    
    # Initialize SymSpell
    sym_spell = SymSpell(max_dictionary_edit_distance=max_edit_distance, prefix_length=7)
    
    # Load built-in English frequency dictionary
    # Try multiple methods to locate the dictionary file
    dictionary_loaded = False
    
    # Method 1: Try loading from symspellpy package directory
    try:
        import os
        import symspellpy
        package_dir = os.path.dirname(symspellpy.__file__)
        dict_path = os.path.join(package_dir, "frequency_dictionary_en_82_765.txt")
        
        if os.path.exists(dict_path):
            dictionary_loaded = sym_spell.load_dictionary(dict_path, term_index=0, count_index=1)
            if dictionary_loaded:
                logger.debug(f"SymSpell dictionary loaded from: {dict_path}")
    except Exception as e:
        logger.warning(f"Method 1 failed to load dictionary: {e}")
    
    # Method 2: Try pkg_resources if Method 1 failed
    if not dictionary_loaded:
        try:
            import pkg_resources
            dict_path = pkg_resources.resource_filename(
                "symspellpy", "frequency_dictionary_en_82_765.txt"
            )
            dictionary_loaded = sym_spell.load_dictionary(dict_path, term_index=0, count_index=1)
            if dictionary_loaded:
                logger.debug(f"SymSpell dictionary loaded via pkg_resources: {dict_path}")
        except Exception as e:
            logger.warning(f"Method 2 failed to load dictionary: {e}")
    
    # Method 3: Try loading from current directory
    if not dictionary_loaded:
        try:
            dictionary_loaded = sym_spell.load_dictionary(
                "frequency_dictionary_en_82_765.txt",
                term_index=0,
                count_index=1
            )
            if dictionary_loaded:
                logger.debug("SymSpell dictionary loaded from current directory")
        except Exception as e:
            logger.warning(f"Method 3 failed to load dictionary: {e}")
    
    if not dictionary_loaded:
        logger.error("Failed to load SymSpell dictionary with all methods!")
        raise FileNotFoundError("Could not locate frequency_dictionary_en_82_765.txt")
    
    logger.info(f"SymSpell dictionary loaded successfully with {sym_spell.word_count} words")
    
    # Add domain vocabulary with high frequency weights
    domain_terms = preprocess_domain_vocab(domain_vocab) if domain_vocab else set()
    
    # Also add default OOAD vocabulary
    domain_terms.update(OOAD_VOCAB)
    
    for term in domain_terms:
        sym_spell.create_dictionary_entry(term, DOMAIN_FREQUENCY)
    
    if domain_terms:
        logger.debug(f"Boosted {len(domain_terms)} domain-specific terms")
    
    # Tokenize the raw text (split on whitespace and common punctuation)
    tokens = re.findall(r'[a-zA-Z]+', raw_text)
    
    corrected_tokens = []
    correction_count = 0
    
    for token in tokens:
        # Skip very short tokens (likely noise)
        if len(token) < 2:
            continue
        
        # Check if token needs correction
        # First, check if it's already in the dictionary (case-insensitive)
        token_lower = token.lower()
        
        # Look up suggestions
        suggestions = sym_spell.lookup(
            token_lower,
            Verbosity.CLOSEST,
            max_edit_distance=max_edit_distance,
            include_unknown=False
        )
        
        if suggestions:
            # Get the best suggestion
            best_suggestion = suggestions[0]
            
            # Only apply correction if:
            # 1. The suggestion is different from the original
            # 2. The edit distance is reasonable (not too far)
            if best_suggestion.term != token_lower and best_suggestion.distance <= max_edit_distance:
                corrected_tokens.append(best_suggestion.term)
                correction_count += 1
                logger.debug(f"Corrected: '{token}' → '{best_suggestion.term}' (distance: {best_suggestion.distance})")
            else:
                # Keep original if it's already correct or very close
                corrected_tokens.append(token_lower)
        else:
            # No suggestions found, keep original
            corrected_tokens.append(token_lower)
            logger.debug(f"No correction found for: '{token}'")
    
    # Phase 2F: Final pass - keyword-proximity correction
    # Check if any corrected token is close to a teacher keyword
    if domain_vocab:
        keyword_corrections = 0
        final_tokens = []
        
        for token in corrected_tokens:
            best_keyword = None
            min_distance = float('inf')
            
            # Check distance to each teacher keyword
            for keyword in domain_terms:
                # Calculate Levenshtein distance
                distance = _levenshtein_distance(token, keyword)
                
                # If within edit distance 1-2 and closer than previous matches
                if distance <= 2 and distance < min_distance:
                    min_distance = distance
                    best_keyword = keyword
            
            # If found a close keyword match, use it
            if best_keyword and min_distance <= 2:
                if token != best_keyword:
                    logger.debug(f"Keyword-proximity correction: '{token}' → '{best_keyword}' (distance: {min_distance})")
                    keyword_corrections += 1
                final_tokens.append(best_keyword)
            else:
                final_tokens.append(token)
        
        corrected_tokens = final_tokens
        if keyword_corrections > 0:
            logger.info(f"Keyword-proximity pass: {keyword_corrections} additional corrections")
    
    corrected_text = ' '.join(corrected_tokens)
    
    logger.info(f"Text correction complete: {correction_count} SymSpell corrections, total tokens: {len(tokens)}")
    
    return corrected_text


def _levenshtein_distance(s1, s2):
    """
    Calculate Levenshtein (edit) distance between two strings.
    
    Args:
        s1: str, first string
        s2: str, second string
    
    Returns:
        int, minimum number of edits needed to transform s1 into s2
    """
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    
    if len(s2) == 0:
        return len(s1)
    
    previous_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            # Cost of insertions, deletions, or substitutions
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    
    return previous_row[-1]